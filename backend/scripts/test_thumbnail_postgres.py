"""Fresh localhost-only migration/RLS/HTTP verification. Reuses isolated PG launcher."""
import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import ssl
import sys
from unittest.mock import patch
from uuid import UUID
import asyncpg
import httpx
import test_public_read_postgres as launcher
from app.main import create_app
from app.core.cursor import CursorCodec
from app.security.public_read_db import audit_public_reader, audit_thumbnail_reader, ROLES_METADATA_SQL
from app.services.public_read_source import PublicReadRuntime
from app.services.public_read_sql import SQLPublicReadSource
from app.services.thumbnail_sql import SQLThumbnailRepository
from app.services.thumbnails import ThumbnailRuntime
from app.services.r2_issuer import R2ReadCredentials

BASE_CHECKS = launcher.run_database_checks
FIXTURE = launcher.ROOT / "backend/tests/fixtures/thumbnail-relay.jpg"
BODY = FIXTURE.read_bytes()
FIXTURE_STORE = UUID("00000000-0000-4000-8000-000000005201")
FIXTURE_ASSET = UUID("00000000-0000-4000-8000-000000005281")
SID = UUID("00000000-0000-4000-8000-000000000001")
OTHER = UUID("00000000-0000-4000-8000-000000000002")
AID = UUID("00000000-0000-4000-8000-000000000801")
AID2 = UUID("00000000-0000-4000-8000-000000000802")
AID3 = UUID("00000000-0000-4000-8000-000000000803")


def sql_file(relative):
    return (launcher.ROOT / relative).read_text(encoding="utf-8")


async def rejected_sql(admin, sql, error_type):
    """The reviewed manual files own BEGIN/COMMIT, including failure rollback."""
    try:
        await admin.execute(sql)
    except error_type:
        await admin.execute("ROLLBACK")
    else:
        raise AssertionError("Expected SQL rejection did not occur")


async def probe_factory(options, certificate, *, legacy=False, failure=None, urls=False):
    """Real startup/pools/TLS/SQL/HTTP; only external R2 and project guard are faked."""
    from app import public_read_dev, thumbnail_dev
    from app.core.database import DatabaseConnectionError
    from app.services.r2_issuer import R2IssuerError
    from app.services.thumbnails import ImageUnavailable
    from check_public_read_runtime import process_environment, verified_client_tls

    assert options["host"] == "localhost"
    port, password = options["port"], options["password"]
    public_url = f"postgresql://quokka_public_reader:{password}@127.0.0.1:{port}/postgres"
    image_password = "intentionally-incorrect" if failure == "image_login" else password
    environment = {
        "DATABASE_URL": public_url,
        "THUMBNAIL_DATABASE_URL": f"postgresql://quokka_public_image_reader:{image_password}@127.0.0.1:{port}/postgres",
        "DATABASE_SSL_ROOT_CERT": str(certificate), "DATABASE_POOL_MAX_SIZE": "1",
        "DATABASE_CONNECT_TIMEOUT_SECONDS": "5", "DATABASE_COMMAND_TIMEOUT_SECONDS": "5",
        "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(b"isolated-thumbnail-recovery-key-123").decode("ascii"),
        "PUBLIC_READ_CURSOR_ENVIRONMENT": "isolated-recovery", "PUBLIC_READ_CURSOR_KEY_VERSION": "v1",
        "THUMBNAIL_URLS_ENABLED": "true" if urls else "false",
        "THUMBNAIL_PUBLIC_ORIGIN": "https://public.example.invalid",
        "R2_ENDPOINT": "https://" + "0" * 32 + ".r2.cloudflarestorage.com",
        "R2_BUCKET_NAME": "synthetic-development-bucket",
        "R2_ISSUER_URL": "https://issuer.example.invalid/internal/r2/temporary-credentials",
        "R2_ISSUER_CA_CERT": str(certificate.parent / "missing-issuer-ca.crt"),
        "R2_ISSUER_SERVICE_BEARER": "SYNTHETIC_ISSUER_TOKEN", "LOG_LEVEL": "WARNING",
    }
    module = public_read_dev if legacy else thumbnail_dev
    pools = []
    open_real = module.open_database

    async def tracked_open(settings):
        pool = await open_real(settings)
        pools.append(pool)
        async with pool.acquire(timeout=5) as connection:
            assert verified_client_tls(connection)
        return pool

    def local_coordinates(settings):
        return (settings.host == "127.0.0.1" and settings.port == port
                and settings.database == "postgres"
                and settings.user in {"quokka_public_reader", "quokka_public_image_reader"})

    class Issuer:
        async def issue_read(self, store_id, asset_id, **kwargs):
            return R2ReadCredentials(f"stores/{store_id}/thumbnails/{asset_id}.jpg",
                "synthetic-access", "synthetic-secret", "synthetic-session",
                datetime.now(timezone.utc) + timedelta(seconds=120))

    class Reader:
        async def read(self, *args):
            assert pools[1].get_idle_size() == 1
            return BODY

    @asynccontextmanager
    async def resource(value):
        yield value

    # The CA failure uses the real issuer startup and a deliberately absent local
    # CA file: it cannot reach any network endpoint. Other probes use no R2 I/O.
    issuer_factory = (module.R2IssuerClient if not legacy and failure == "issuer_ca"
                      else lambda *args: resource(Issuer()))
    with (process_environment(environment),
          patch.object(module, "matches_development_project", local_coordinates),
          patch.object(module, "open_database", tracked_open)):
        from contextlib import ExitStack
        with ExitStack() as mocks:
            if not legacy:
                mocks.enter_context(patch.object(module, "R2IssuerClient", issuer_factory))
                mocks.enter_context(patch.object(module, "R2ObjectReader", lambda *args: resource(Reader())))
            application = module.create_app()
            try:
                async with application.router.lifespan_context(application):
                    if failure is not None:
                        raise AssertionError("Expected startup failure did not occur")
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),
                                                 base_url="https://public.example.invalid") as client:
                        for path in ("/stores?limit=1", f"/stores/{SID}", f"/stores/{SID}/menus?limit=1"):
                            response = await client.get(path)
                            assert response.status_code == 200
                            assert response.headers["cache-control"] == "no-store"
                        detail = (await client.get(f"/stores/{SID}")).json()["item"]
                        if urls:
                            assert detail["thumbnail_url"].endswith(f"/stores/{SID}/thumbnails/{AID3}")
                        else:
                            assert detail["thumbnail_url"] is None
                        if legacy:
                            assert (await client.get(f"/stores/{SID}/thumbnails/{AID}")).status_code == 404
                            for path in ("/stores", f"/stores/{SID}/menus"):
                                first = (await client.get(path, params={"limit": 1})).json()
                                assert first["next_cursor"] is not None
                                second = await client.get(path, params={"limit": 1, "cursor": first["next_cursor"]})
                                assert second.status_code == 200 and second.headers["cache-control"] == "no-store"
                                assert first["items"][0]["id"] != second.json()["items"][0]["id"]
                                if path.endswith("/menus"):
                                    assert {first["items"][0]["price"], second.json()["items"][0]["price"]} == {0, None}
            except (DatabaseConnectionError, R2IssuerError, ImageUnavailable) as error:
                if failure is None:
                    raise
                expected = {"image_login": DatabaseConnectionError, "issuer_ca": R2IssuerError,
                            "missing_grants": ImageUnavailable}
                assert isinstance(error, expected[failure])
                if failure == "issuer_ca":
                    assert error.kind == "client_error" and len(pools) == 2
                elif failure == "image_login":
                    assert len(pools) == 1
            finally:
                assert pools and all(pool._closed for pool in pools)
                assert application.state.public_read_runtime is None
                if not legacy:
                    assert application.state.thumbnail_runtime is None


async def check_fixture_and_recovery(admin, public_pool, options, certificate):
    register = sql_file("supabase/fixtures/thumbnail_relay_register.sql")
    revoke = sql_file("supabase/fixtures/thumbnail_relay_revoke.sql")
    fallback = sql_file("supabase/migrations/manual/thumbnail_public_read_fallback.sql")
    resume = sql_file("supabase/migrations/manual/thumbnail_public_read_resume.sql")
    assert len(BODY) == 4726
    assert hashlib.sha256(BODY).hexdigest() == "dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1"
    await rejected_sql(admin, register, asyncpg.RaiseError)
    await rejected_sql(admin, revoke, asyncpg.RaiseError)
    await admin.execute("SET quokka.allow_thumbnail_fixture = 'development-only'")
    await admin.execute("SELECT set_config('quokka.thumbnail_fixture_verified_sha256', $1, false)",
                        hashlib.sha256(BODY).hexdigest())
    await rejected_sql(admin, register.replace("COMMIT;", "SELECT 1 / 0; COMMIT;"), asyncpg.DivisionByZeroError)
    assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM public.stores WHERE id=$1)", FIXTURE_STORE)
    assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM public.image_assets WHERE id=$1)", FIXTURE_ASSET)
    # Existing asset collision occurs after the store INSERT and must still roll
    # back that newly inserted store, without changing the existing asset.
    existing = await admin.fetchrow("SELECT * FROM public.image_assets WHERE id=$1", AID)
    await rejected_sql(admin, register.replace(str(FIXTURE_ASSET), str(AID)), asyncpg.UniqueViolationError)
    assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM public.stores WHERE id=$1)", FIXTURE_STORE)
    assert await admin.fetchrow("SELECT * FROM public.image_assets WHERE id=$1", AID) == existing
    await admin.execute(register)
    await rejected_sql(admin, register, asyncpg.UniqueViolationError)
    asset = await admin.fetchrow("SELECT * FROM public.image_assets WHERE id=$1", FIXTURE_ASSET)
    assert (asset["byte_length"], asset["sha256"], asset["width"], asset["height"]) == (
        len(BODY), hashlib.sha256(BODY).hexdigest(), 512, 512)

    repo = SQLThumbnailRepository(await asyncpg.create_pool(user="quokka_public_image_reader",
        min_size=0, max_size=1, **options))
    try:
        class Issuer:
            async def issue_read(self, store_id, asset_id, **kwargs):
                return R2ReadCredentials(f"stores/{store_id}/thumbnails/{asset_id}.jpg",
                    "synthetic-access", "synthetic-secret", "synthetic-session",
                    datetime.now(timezone.utc) + timedelta(seconds=120))
        class Reader:
            calls = 0
            async def read(self, *args):
                self.calls += 1
                return BODY
        reader = Reader()
        runtime = ThumbnailRuntime(repo, Issuer(), reader, 1048576)
        source = PublicReadRuntime(SQLPublicReadSource(public_pool, thumbnails=True),
            CursorCodec(b"fixture-thumbnail-key-material-123", "local", "v1", lambda: datetime.now(timezone.utc)),
            thumbnail_origin="https://public.example.invalid")
        application = create_app(public_read_runtime=source, thumbnail_runtime=runtime)
        path = f"/stores/{FIXTURE_STORE}/thumbnails/{FIXTURE_ASSET}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),
                                     base_url="https://public.example.invalid") as client:
            response = await client.get(path)
            assert response.status_code == 200 and response.content == BODY
            assert response.headers["content-type"] == "image/jpeg"
            assert response.headers["cache-control"] == "no-store"
            detail = await client.get(f"/stores/{FIXTURE_STORE}")
            assert detail.json()["item"]["thumbnail_url"].endswith(path)
            await admin.execute(revoke)
            tombstone = await admin.fetchval("SELECT revoked_at FROM public.image_assets WHERE id=$1", FIXTURE_ASSET)
            await admin.execute(revoke)
            assert await admin.fetchval("SELECT revoked_at FROM public.image_assets WHERE id=$1", FIXTURE_ASSET) == tombstone
            for headers in ({}, {"if-none-match": "*"}):
                response = await client.get(path, headers=headers)
                assert response.status_code == 404 and response.headers["cache-control"] == "no-store"
            assert reader.calls == 1
            assert (await client.get(f"/stores/{FIXTURE_STORE}")).json()["item"]["thumbnail_url"] is None
            assert await admin.fetchval("SELECT thumbnail_asset_id FROM public.stores WHERE id=$1", FIXTURE_STORE) is None
            listing = (await client.get("/stores?limit=100")).json()
            assert next(item for item in listing["items"] if item["id"] == str(FIXTURE_STORE))["thumbnail_url"] is None
            replacement = UUID("00000000-0000-4000-8000-000000005282")
            async with admin.transaction():
                await admin.execute("INSERT INTO public.image_assets(id,store_id,content_type,byte_length,sha256,width,height,stored_at,is_public_eligible) "
                    "VALUES($1,$2,'image/jpeg',$3,$4,512,512,now(),true)",
                    replacement, FIXTURE_STORE, len(BODY), hashlib.sha256(BODY).hexdigest())
                await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2", replacement, FIXTURE_STORE)
            await admin.execute(revoke)
            assert await admin.fetchval("SELECT thumbnail_asset_id FROM public.stores WHERE id=$1", FIXTURE_STORE) == replacement
            await admin.execute("UPDATE public.stores SET is_public=false WHERE id=$1", FIXTURE_STORE)
            for route in (path, f"/stores/{FIXTURE_STORE}", f"/stores/{FIXTURE_STORE}/menus"):
                assert (await client.get(route)).status_code == 404
            listing = (await client.get("/stores?limit=100")).json()
            assert all(item["id"] != str(FIXTURE_STORE) for item in listing["items"])
    finally:
        await repo.pool.close()

    # Restore only the harness's original synthetic public parent before probing
    # the legacy app; the new fixture stays private and its tombstone is retained.
    await admin.execute("UPDATE public.stores SET is_public=true WHERE id=$1", SID)
    await probe_factory(options, certificate, failure="image_login")
    await probe_factory(options, certificate, failure="issuer_ca")
    before = await admin.fetch("SELECT * FROM public.image_assets ORDER BY id")
    references = await admin.fetch("SELECT id,thumbnail_asset_id FROM public.stores ORDER BY id")
    await rejected_sql(admin, fallback, asyncpg.RaiseError)
    await admin.execute("SET quokka.allow_thumbnail_maintenance = 'development-only'")
    await admin.execute(fallback)
    async with public_pool.acquire() as connection:
        async with connection.transaction(readonly=True):
            assert (await audit_public_reader(connection)).passed
            assert not (await audit_public_reader(connection, thumbnails=True)).passed
    await probe_factory(options, certificate, legacy=True)
    await probe_factory(options, certificate, failure="missing_grants")
    assert await admin.fetch("SELECT * FROM public.image_assets ORDER BY id") == before
    assert await admin.fetch("SELECT id,thumbnail_asset_id FROM public.stores ORDER BY id") == references
    assert await admin.fetchval("SELECT relforcerowsecurity FROM pg_class WHERE oid='public.image_assets'::regclass")
    await admin.execute("RESET quokka.allow_thumbnail_maintenance")
    await rejected_sql(admin, resume, asyncpg.RaiseError)
    await admin.execute("SET quokka.allow_thumbnail_maintenance = 'development-only'")
    await admin.execute(resume)
    async with public_pool.acquire() as connection:
        async with connection.transaction(readonly=True):
            assert not (await audit_public_reader(connection)).passed
            assert (await audit_public_reader(connection, thumbnails=True)).passed
    await probe_factory(options, certificate)
    assert await admin.fetch("SELECT * FROM public.image_assets ORDER BY id") == before
    assert await admin.fetch("SELECT id,thumbnail_asset_id FROM public.stores ORDER BY id") == references
    await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2", AID3, SID)
    await probe_factory(options, certificate, urls=True)
    print("PASS: checked-in JPEG registration atomicity/collision, revocation/null/private, retained tombstones", flush=True)
    print("PASS: real image-login/issuer-CA startup failures, closed pools, manual fallback -> legacy HTTP -> resume", flush=True)


async def check_reader_audit_guards(admin, pool, *, image):
    """Local cluster only: prove the SQL role gate and metadata failures directly."""
    reader = "quokka_public_image_reader" if image else "quokka_public_reader"
    group = "quokka_public_image_read" if image else "quokka_public_read"
    extra = "quokka_public_read" if image else "quokka_public_image_read"
    column = "name" if image else "is_public_eligible"

    async def inspect():
        async with pool.acquire() as connection:
            async with connection.transaction(isolation="repeatable_read", readonly=True):
                row = await connection.fetchrow(ROLES_METADATA_SQL, reader, group)
                audit = (await audit_thumbnail_reader(connection) if image
                         else await audit_public_reader(connection, thumbnails=True))
                return row, audit

    try:
        await admin.execute(f"ALTER ROLE {group} CREATEDB")
        row, audit = await inspect()
        assert row["metadata"] is None and "PRIVILEGED_ROLE" in audit.findings
    finally:
        await admin.execute(f"ALTER ROLE {group} NOCREATEDB")
    try:
        await admin.execute(f"GRANT {extra} TO {reader}")
        row, audit = await inspect()
        assert row["metadata"] is None and "UNEXPECTED_ROLE_MEMBERSHIP" in audit.findings
    finally:
        await admin.execute(f"REVOKE {extra} FROM {reader}")
    try:
        await admin.execute("ALTER TABLE public.image_assets NO FORCE ROW LEVEL SECURITY")
        row, audit = await inspect()
        assert row["metadata"] is not None and "TABLE_RLS_REQUIRED" in audit.findings
    finally:
        await admin.execute("ALTER TABLE public.image_assets FORCE ROW LEVEL SECURITY")
    try:
        await admin.execute(f"GRANT SELECT({column}) ON public.stores TO {group}")
        _, audit = await inspect()
        assert "UNEXPECTED_COLUMN_READ" in audit.findings
    finally:
        await admin.execute(f"REVOKE SELECT({column}) ON public.stores FROM {group}")
    _, audit = await inspect()
    assert audit.passed
    print(f"PASS: combined {'image' if image else 'JSON'} audit role gate and RLS/column failures", flush=True)


async def check_json_roundtrips(admin, pool):
    """Actual restricted-login SQL: five application queries per JSON request."""
    calls = []

    class Connection:
        def __init__(self, connection):
            self.connection = connection

        def transaction(self, **kwargs):
            return self.connection.transaction(**kwargs)

        async def fetchrow(self, query, *args):
            calls.append(query)
            return await self.connection.fetchrow(query, *args)

        async def fetch(self, query, *args):
            calls.append(query)
            return await self.connection.fetch(query, *args)

        async def fetchval(self, query, *args):
            calls.append(query)
            return await self.connection.fetchval(query, *args)

    class Pool:
        @asynccontextmanager
        async def acquire(self, **kwargs):
            async with pool.acquire(**kwargs) as connection:
                yield Connection(connection)

    runtime = PublicReadRuntime(SQLPublicReadSource(Pool(), thumbnails=True),
        CursorCodec(b"synthetic-json-roundtrip-key" * 2, "local", "v1", lambda: datetime.now(timezone.utc)),
        thumbnail_origin="https://public.example.invalid")
    assert runtime.source_timeout == 5
    app = create_app(public_read_runtime=runtime)
    expected = f"https://public.example.invalid/stores/{SID}/thumbnails/{AID}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://public.example.invalid") as client:
        for _ in range(3):
            for path in ("/stores?limit=2", f"/stores/{SID}", f"/stores/{SID}/menus?limit=2"):
                calls.clear()
                response = await client.get(path)
                assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
                assert len(calls) == 5
                if "/menus" not in path:
                    item = response.json()["item"] if path.endswith(str(SID)) else next(
                        item for item in response.json()["items"] if item["id"] == str(SID))
                    assert item["thumbnail_url"] == expected
        detail, menus = await asyncio.gather(client.get(f"/stores/{SID}"), client.get(f"/stores/{SID}/menus"))
        assert detail.status_code == menus.status_code == 200
        assert detail.json()["item"]["thumbnail_url"] == expected
        # Traverse real keyset pages with projected assets for both sort orders.
        for sort in ("newest", "distance"):
            cursor, seen = None, set()
            for _ in range(200):
                params = dict(limit=2, sort=sort)
                if sort == "distance":
                    params.update(latitude=37, longitude=127)
                if cursor:
                    params["cursor"] = cursor
                response = await client.get("/stores", params=params)
                assert response.status_code == 200
                data = response.json()
                ids = [item["id"] for item in data["items"]]
                assert not seen.intersection(ids)
                seen.update(ids)
                cursor = data["next_cursor"]
                if cursor is None:
                    break
            else:
                raise AssertionError("Thumbnail keyset traversal did not terminate")
            assert str(SID) in seen and str(OTHER) not in seen
        # RLS must hide an asset even when the parent still points at it.
        await admin.execute("UPDATE public.image_assets SET is_public_eligible=false WHERE id=$1", AID)
        for path in ("/stores?limit=2", f"/stores/{SID}"):
            response = await client.get(path)
            assert response.status_code == 200
            item = response.json()["item"] if path.endswith(str(SID)) else next(
                item for item in response.json()["items"] if item["id"] == str(SID))
            assert item["thumbnail_url"] is None
        await admin.execute("UPDATE public.image_assets SET is_public_eligible=true WHERE id=$1", AID)
        # Keep the former duplicate-reference failure behavior: an accidentally
        # broadened local policy must not make the scalar projection pick a row.
        try:
            await admin.execute("CREATE POLICY synthetic_extra_thumbnail ON public.image_assets FOR SELECT "
                                "TO quokka_public_read USING (store_id='00000000-0000-4000-8000-000000000001')")
            for path in ("/stores?limit=2", f"/stores/{SID}"):
                response = await client.get(path)
                assert response.status_code == 503
                assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
                assert response.headers["cache-control"] == "no-store"
        finally:
            await admin.execute("DROP POLICY synthetic_extra_thumbnail ON public.image_assets")
        assert (await client.get(f"/stores/{SID}")).json()["item"]["thumbnail_url"] == expected
    print("PASS: JSON five-query bound, repeated 200/URLs, detail+menus concurrency, keyset pages, asset RLS/null and duplicate rejection at unchanged 5s", flush=True)


async def run(port, password, certificate):
    await BASE_CHECKS(port,password,certificate)
    context=ssl.create_default_context(cafile=str(certificate))
    options=dict(host="localhost",port=port,database="postgres",password=password,ssl=context)
    admin=await asyncpg.connect(user="postgres",**options)
    image_pool=public_pool=None
    try:
        migration=sql_file("supabase/migrations/202612070001_thumbnail_relay.sql")
        await rejected_sql(admin, migration.replace("COMMIT;", "SELECT 1 / 0; COMMIT;"), asyncpg.DivisionByZeroError)
        assert await admin.fetchval("SELECT to_regclass('public.image_assets')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_public_image_reader')")
        await probe_factory(options, certificate, legacy=True)
        await admin.execute(migration)
        await admin.execute("ALTER ROLE quokka_public_image_reader PASSWORD '"+password+"'")
        public_pool=await asyncpg.create_pool(user="quokka_public_reader",min_size=0,max_size=1,**options)
        image_pool=await asyncpg.create_pool(user="quokka_public_image_reader",min_size=0,max_size=1,**options)
        await check_reader_audit_guards(admin, image_pool, image=True)
        await check_reader_audit_guards(admin, public_pool, image=False)
        async with public_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                assert not (await audit_public_reader(conn)).passed
                assert (await audit_public_reader(conn,thumbnails=True)).passed
                try:
                    async with conn.transaction():
                        await conn.fetch("SELECT object_key FROM public.image_assets")
                except asyncpg.InsufficientPrivilegeError:
                    pass
                else:
                    raise AssertionError("Public JSON reader exposed private storage key")
        async with image_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                assert (await audit_thumbnail_reader(conn)).passed
                for query in ("SELECT name FROM public.stores","UPDATE public.stores SET thumbnail_asset_id=NULL"):
                    try:
                        async with conn.transaction():
                            await conn.execute(query)
                    except (asyncpg.InsufficientPrivilegeError,asyncpg.ReadOnlySQLTransactionError):
                        pass
                    else:
                        raise AssertionError("Image reader permission widened")
        for identity,store_id in ((AID,SID),(AID2,OTHER),(AID3,SID)):
            await admin.execute("INSERT INTO public.image_assets(id,store_id,content_type,byte_length,sha256,width,height,stored_at,is_public_eligible) "
                "VALUES($1,$2,'image/jpeg',$3,$4,512,512,now(),true)",identity,store_id,len(BODY),hashlib.sha256(BODY).hexdigest())
        await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID,SID)
        await check_json_roundtrips(admin, public_pool)
        try:
            async with admin.transaction():
                await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID2,SID)
        except asyncpg.ForeignKeyViolationError:
            pass
        else:
            raise AssertionError("Cross-store reference accepted")
        for query in ("DELETE FROM public.image_assets WHERE id=$1",
                      "UPDATE public.image_assets SET sha256=repeat('0',64) WHERE id=$1"):
            try:
                async with admin.transaction():
                    await admin.execute(query,AID)
            except asyncpg.RaiseError:
                pass
            else:
                raise AssertionError("Immutable asset/tombstone changed")
        repo=SQLThumbnailRepository(image_pool)
        assert await repo.load(SID,AID,5) is not None
        assert await repo.load(OTHER,AID2,5) is None  # private parent
        assert await repo.load(OTHER,AID,5) is None
        class Issuer:
            async def issue_read(self,store_id,asset_id,**kwargs):
                return R2ReadCredentials(f"stores/{store_id}/thumbnails/{asset_id}.jpg",
                    "synthetic-access","synthetic-secret","synthetic-session",
                    datetime.now(timezone.utc)+timedelta(seconds=120))
        class Reader:
            async def read(self,*args):
                assert image_pool.get_idle_size()==1, "DB connection held across HTTP"
                return BODY
        runtime=ThumbnailRuntime(repo,Issuer(),Reader(),1048576)
        source=PublicReadRuntime(SQLPublicReadSource(public_pool,thumbnails=True),
            CursorCodec(b"synthetic-thumbnail-cursor-key"*2,"local","v1",lambda:datetime.now(timezone.utc)),
            thumbnail_origin="https://public.example.invalid")
        app=create_app(public_read_runtime=source,thumbnail_runtime=runtime)
        path=f"/stores/{SID}/thumbnails/{AID}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="https://public.example.invalid") as client:
            result=await client.get(path)
            assert result.status_code==200 and result.content==BODY and result.headers["cache-control"]=="no-store"
            detail=await client.get(f"/stores/{SID}")
            assert detail.status_code==200 and detail.json()["item"]["thumbnail_url"].endswith(path)
            await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID3,SID)
            assert (await client.get(path)).status_code==404
            assert (await client.get(f"/stores/{SID}/thumbnails/{AID3}")).status_code==200
            assert (await client.get(f"/stores/{SID}")).json()["item"]["thumbnail_url"].endswith(str(AID3))
            await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID,SID)
            await admin.execute("UPDATE public.image_assets SET revoked_at=now() WHERE id=$1",AID)
            assert (await client.get(path,headers={"if-none-match":"*"})).status_code==404
            assert (await client.get(f"/stores/{SID}")).json()["item"]["thumbnail_url"] is None
            try:
                async with admin.transaction():
                    await admin.execute("UPDATE public.image_assets SET revoked_at=NULL WHERE id=$1",AID)
            except asyncpg.RaiseError:
                pass
            else:
                raise AssertionError("Revoked version revived")
            await admin.execute("UPDATE public.stores SET is_public=false WHERE id=$1",SID)
            assert (await client.get(path)).status_code==404
            assert (await client.get(f"/stores/{SID}")).status_code==404
        print("PASS: thumbnail migration, actual role RLS/column isolation, same-store FK, revocation, no DB held across HTTP, public 200 -> 404/null -> private 404",flush=True)
        await check_fixture_and_recovery(admin, public_pool, options, certificate)
    finally:
        if image_pool is not None:
            await image_pool.close()
        if public_pool is not None:
            await public_pool.close()
        await admin.close()

if __name__=="__main__":
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
