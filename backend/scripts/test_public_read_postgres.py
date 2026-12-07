"""Run SQL/RLS tests ONLY in a fresh, temporary localhost PostgreSQL cluster.

Requires existing portable PostgreSQL binaries. Does not load .env or contact
Supabase. The temporary server is stopped in finally; artifacts stay ignored.
"""

import argparse
import asyncio
import contextlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import asyncpg
from app.security.public_read_db import audit_public_reader, verify_fixture_visibility

ROOT = Path(__file__).resolve().parents[2]


def create_local_tls_material(folder: Path) -> Path:
    """Short-lived localhost certificate, never a replacement for Supabase's CA."""
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256()))
    private = folder / "server.key"
    descriptor = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    public = folder / "server.crt"
    public.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return public


async def check_development_factory(admin, options, certificate):
    """Exercise the actual app/pool/TLS; only the local project guard is substituted."""
    import base64
    from urllib.parse import quote
    from unittest.mock import patch
    from app.public_read_dev import create_app
    from check_public_read_runtime import process_environment, verify_application
    assert options["host"] == "127.0.0.1"
    environment = dict(os.environ)
    environment.update({
        "DATABASE_URL": f"postgresql://quokka_public_reader:{quote(options['password'], safe='')}@127.0.0.1:{options['port']}/postgres",
        "DATABASE_SSL_ROOT_CERT": str(certificate), "DATABASE_POOL_MAX_SIZE": "1",
        "DATABASE_CONNECT_TIMEOUT_SECONDS": "10", "DATABASE_COMMAND_TIMEOUT_SECONDS": "5",
        "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
        "PUBLIC_READ_CURSOR_ENVIRONMENT": "isolated-local-test", "PUBLIC_READ_CURSOR_KEY_VERSION": "v1",
        "LOG_LEVEL": "WARNING",
    })
    # Production remains pinned to its designated project. This test substitutes
    # only that coordinate guard for this newly-created loopback cluster.
    def local_coordinates(settings):
        return (settings.host == "127.0.0.1" and settings.port == options["port"]
                and settings.user == "quokka_public_reader" and settings.database == "postgres")
    with process_environment(environment), patch("app.public_read_dev.matches_development_project", local_coordinates):
        result = await verify_application(create_app(source_timeout=1), admin=admin)
    assert result["list_cursor_continuation_exercised"]
    print("PASS: actual development factory with verified localhost TLS, list/menu cursors and private parents", flush=True)
    print("PASS: committed local revocation/restore, real SQL timeout/caller cancellation, single-connection pool reuse/shutdown", flush=True)


async def check_catalog_sql(admin, reader):
    """Compare bounded JSONB output and snapshot/version behavior as the reader."""
    import json
    from datetime import datetime, timezone
    from app.services.public_read import ReadQuery
    from app.services.public_read_source import PublicReadRequest
    from app.services.public_read_sql import CATALOG_LIMIT, CATALOG_SQL, SQLPublicReadReader

    def decoded(record):
        return {name: json.loads(record[name]) for name in ("categories", "regions", "versions")}

    original = await admin.fetchval("SELECT name FROM public.store_categories WHERE code = 'fixture-food'")
    intent = PublicReadRequest("list", datetime(2026, 12, 7, tzinfo=timezone.utc), query=ReadQuery())
    try:
        async with reader.transaction(isolation="repeatable_read", readonly=True):
            assert (await audit_public_reader(reader)).passed
            combined = decoded(await reader.fetchrow(CATALOG_SQL, CATALOG_LIMIT + 1))
            categories = await reader.fetch("SELECT code,name,is_active FROM public.store_categories ORDER BY code LIMIT $1", CATALOG_LIMIT + 1)
            regions = await reader.fetch("SELECT code,name,level,parent_code,is_active FROM public.regions ORDER BY code LIMIT $1", CATALOG_LIMIT + 1)
            versions = await reader.fetch("SELECT version FROM public.public_read_catalog LIMIT 2")
            assert combined == dict(categories=[dict(r) for r in categories], regions=[dict(r) for r in regions],
                                    versions=[dict(version=str(r["version"])) for r in versions])
            limited = decoded(await reader.fetchrow(CATALOG_SQL, 1))
            assert limited["categories"] == combined["categories"][:1]
            assert limited["regions"] == combined["regions"][:1]
            empty = decoded(await reader.fetchrow(CATALOG_SQL, 0))
            assert empty == dict(categories=[], regions=[], versions=combined["versions"])
            await admin.execute("UPDATE public.store_categories SET name = '가상 카탈로그 동시 변경' WHERE code = 'fixture-food'")
            current = SQLPublicReadReader(reader, intent)
            await current.prepare()
            assert current.metadata.category_names["fixture-food"] == original
            assert current.metadata.catalog.version == combined["versions"][0]["version"]
        async with reader.transaction(isolation="repeatable_read", readonly=True):
            current = SQLPublicReadReader(reader, intent)
            await current.prepare()
            assert current.metadata.category_names["fixture-food"] == "가상 카탈로그 동시 변경"
            assert current.metadata.catalog.version != combined["versions"][0]["version"]
        print("PASS: combined catalog matches legacy SQL, per-input bounds/empty arrays, restricted reader and repeatable-read version consistency", flush=True)
    finally:
        await admin.execute("UPDATE public.store_categories SET name = $1 WHERE code = 'fixture-food'", original)


async def check_sql_http_source(admin, options):
    """Compare real SQL HTTP pages against the canonical complete-snapshot code."""
    from datetime import datetime, timedelta, timezone
    from uuid import UUID
    import httpx
    from fastapi import FastAPI
    from app.api.public_read import create_public_read_router
    from app.core.cursor import CursorCodec
    from app.schemas.public_read import Page, StoreSummary, summary_dto
    from app.services.public_read import Location, Menu, ReadQuery, Session, Store, list_stores
    from app.services.public_read_source import PublicReadRuntime, PublicReadSnapshot
    from app.services.public_read_sql import SQLPublicReadSource, STORE_COLUMNS, SESSION_COLUMNS, MENU_COLUMNS
    now = datetime(2026, 12, 2, 3, tzinfo=timezone.utc)
    for i in range(40):
        identity = UUID(int=1000+i)
        await admin.execute("INSERT INTO public.stores(id,name,category_code,base_region_code,is_public,is_public_eligible,created_at) VALUES ($1,$2,'fixture-food','fixture-sigungu',true,true,$3)",
            identity, f"가상 SQL 매장 {i}", now - timedelta(seconds=i % 4, microseconds=i))
        name = "needle 메뉴" if i % 2 else "가상 %_' 메뉴"
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_public,is_selling) VALUES ($1,$2,$3,$4,true,true)",
            UUID(int=2000+i), identity, name, 0 if i % 2 else None)
        kind = i % 10
        if kind == 0:
            continue
        start = now + timedelta(hours=1) if kind == 3 else now - timedelta(hours=1)
        end = start + timedelta(hours=2)
        if kind == 1:
            end = now - timedelta(minutes=1)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,is_public,is_closed_all,region_code,latitude,longitude,early_end_at) VALUES ($1,$2,$3,$4,$5,true,$6,$7,$8,$9,$10)",
            UUID(int=3000+i), identity, start, end, "cancelled" if kind == 4 else "confirmed", kind == 5,
            None if kind == 7 else "fixture-sigungu", None if kind in (7,9) else float(i % 5),
            None if kind in (7,9) else float(i % 7), now - timedelta(minutes=1) if kind == 8 else None)
        if kind == 6:
            await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,is_public) VALUES ($1,$2,$3,$4,'confirmed',true)",
                UUID(int=4000+i), identity, start + timedelta(minutes=1), end + timedelta(minutes=1))
    pool = await asyncpg.create_pool(user="quokka_public_reader", min_size=0, max_size=2,
        command_timeout=5, statement_cache_size=0, **options)
    try:
        source = SQLPublicReadSource(pool)
        from app.services.public_read_source import PublicReadRequest
        # Full reference snapshots are test-only on this tiny, fresh cluster.
        async with source.open(PublicReadRequest("list", now, query=ReadQuery())) as reference:
            c = reference.connection
            rows = await c.fetch(f"SELECT {STORE_COLUMNS} FROM public.stores")
            schedules = await c.fetch(f"SELECT {SESSION_COLUMNS} FROM public.business_sessions")
            menus = await c.fetch(f"SELECT {MENU_COLUMNS} FROM public.menus")
            stores = tuple(Store(r["id"],r["name"],r["category_code"],r["created_at"],
                tuple(Session(s["id"],s["start_at"],s["end_at"],Location(s["region_code"],s["place_name"],s["latitude"],s["longitude"]),
                    status=s["status"],closed_all=s["is_closed_all"],early_end_at=s["early_end_at"])
                    for s in schedules if s["store_id"] == r["id"]),
                tuple(Menu(m["name"],id=m["id"],price=m["price"],sold_out=m["is_sold_out"],display_order=m["display_order"])
                    for m in menus if m["store_id"] == r["id"]),r["base_region_code"],description=r["description"]) for r in rows)
            snapshot = PublicReadSnapshot(stores, reference.metadata.catalog, reference.metadata.category_names, reference.metadata.region_names)
        codec = CursorCodec(b"local-postgres-synthetic-key-32bytes", "local-test", "v1", lambda: now)
        app = FastAPI()
        app.include_router(create_public_read_router(PublicReadRuntime(source, codec)))
        requests = 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://local.invalid") as client:
            variants = [ReadQuery(limit=3), ReadQuery(sort="distance",latitude=0,longitude=0,limit=4),
                ReadQuery(q="needle",limit=2), ReadQuery(q="%_'",limit=3),
                ReadQuery(region="fixture-sido",limit=3), ReadQuery(region="fixture-sigungu",open_now=True,limit=2),
                ReadQuery(open_now=True,sort="distance",latitude=0,longitude=0,limit=3),
                ReadQuery(q="no-match",limit=2), ReadQuery(category="fixture-food",limit=4)]
            for query in variants:
                cursor = None
                for _ in range(100):
                    values = {k:str(v).lower() if type(v) is bool else str(v) for k,v in vars(query).items() if v is not None}
                    if cursor is not None:
                        values["cursor"] = cursor
                    response = await client.get("/stores",params=values)
                    if response.status_code != 200:
                        print("SQL page HTTP failure:", response.status_code, response.json().get("error",{}).get("code"), flush=True)
                    assert response.status_code == 200
                    expected = list_stores(snapshot.stores,query,snapshot.catalog,frozenset(snapshot.category_names),now,codec,cursor)
                    body = Page[StoreSummary](items=tuple(summary_dto(item,snapshot) for item in expected.items),next_cursor=expected.next_cursor).model_dump(mode="json")
                    assert response.json() == body, "SQL and canonical snapshot pages differ"
                    requests += 1
                    cursor = response.json()["next_cursor"]
                    if cursor is None:
                        break
                else:
                    raise AssertionError("Pagination failed to terminate")
            public_id = "00000000-0000-4000-8000-000000000001"
            detail = await client.get(f"/stores/{public_id}")
            assert detail.status_code == 200 and set(detail.json()["item"]) == {
                "id","name","category","thumbnail_url","is_open","display_location","distance_m","description","current_session","next_session"}
            menu1 = await client.get(f"/stores/{public_id}/menus",params={"limit":1})
            assert menu1.status_code == 200 and menu1.json()["items"][0]["price"] == 0
            menu2 = await client.get(f"/stores/{public_id}/menus",params={"limit":1,"cursor":menu1.json()["next_cursor"]})
            assert menu2.status_code == 200 and menu2.json()["items"][0]["price"] is None
            assert menu2.json()["next_cursor"] is None
            hidden = await client.get("/stores/00000000-0000-4000-8000-000000000002/menus",params={"cursor":"x"*2049})
            assert hidden.status_code == 404
            malformed = await client.get("/stores",params={"cursor":"invalid"})
            assert malformed.status_code == 400 and malformed.json()["error"]["code"] == "INVALID_CURSOR"
            for invalid in ({"limit":"101"},{"latitude":"0"},{"sort":"unknown"},{"category":"unknown"}):
                assert (await client.get("/stores",params=invalid)).status_code == 400
            first = await client.get("/stores?limit=1")
            old_cursor = first.json()["next_cursor"]
            await admin.execute("UPDATE public.regions SET name = '가상 카탈로그 변경' WHERE code = 'fixture-sido'")
            changed = await client.get("/stores",params={"limit":1,"cursor":old_cursor})
            assert changed.status_code == 400 and changed.json()["error"]["code"] == "INVALID_CURSOR"
            await admin.execute("UPDATE public.stores SET is_public = false WHERE id = $1",UUID(public_id))
            assert (await client.get(f"/stores/{public_id}")).status_code == 404
            assert (await client.get(f"/stores/{public_id}/menus?cursor=invalid")).status_code == 404
            await admin.execute("UPDATE public.stores SET is_public = true WHERE id = $1",UUID(public_id))
            class SlowSQLSource(SQLPublicReadSource):
                @contextlib.asynccontextmanager
                async def open(self, request):
                    async with super().open(request) as page:
                        await page.connection.execute("SELECT pg_sleep(1)")
                        yield page
            slow_app = FastAPI()
            slow_app.include_router(create_public_read_router(PublicReadRuntime(SlowSQLSource(pool),codec,source_timeout=0.03)))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=slow_app),base_url="http://local.invalid") as slow:
                assert (await slow.get("/stores")).status_code == 503
            assert (await client.get("/stores")).status_code == 200
            assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE usename = 'quokka_public_reader' AND state = 'idle in transaction')")
            from unittest.mock import patch
            for bound in ("CATALOG_LIMIT", "SESSION_LIMIT"):
                with patch("app.services.public_read_sql."+bound,0):
                    bounded = await client.get("/stores")
                    assert bounded.status_code == 503
                    assert bounded.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
            await admin.execute("ALTER TABLE public.stores DISABLE ROW LEVEL SECURITY")
            try:
                assert (await client.get("/stores")).status_code == 503
            finally:
                await admin.execute("ALTER TABLE public.stores ENABLE ROW LEVEL SECURITY")
            assert (await client.get("/stores")).status_code == 200
        print(f"PASS: SQL HTTP/reference parity across {requests} list pages, detail/menu/null/404/400",flush=True)
        print("PASS: SQL HTTP catalog cursor invalidation, revocation, cancellation and pool reuse",flush=True)
    finally:
        await pool.close()


async def run_database_checks(port: int, password: str, certificate: Path) -> None:
    options = dict(host="127.0.0.1", port=port, database="postgres", password=password, ssl=False)
    admin = await asyncpg.connect(user="postgres", **options)
    reader = None
    migration = (ROOT / "supabase/migrations/202612020001_public_read_candidate.sql").read_text(encoding="utf-8")
    seed = (ROOT / "supabase/seed.sql").read_text(encoding="utf-8")
    try:
        await admin.execute("CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS")
        try:
            await admin.execute(migration.replace("COMMIT;", "SELECT 1 / 0; COMMIT;"))
        except asyncpg.DivisionByZeroError:
            await admin.execute("ROLLBACK")
        else:
            raise AssertionError("Injected migration failure did not occur")
        assert await admin.fetchval("SELECT to_regclass('public.stores')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'quokka_public_read')")
        await admin.execute(migration)
        try:
            await admin.execute(seed)
        except asyncpg.RaiseError:
            await admin.execute("ROLLBACK")
        else:
            raise AssertionError("Seed ran without explicit development acknowledgement")
        await admin.execute("SET quokka.allow_fixture_seed = 'development-only'")
        await admin.execute(seed)
        # Random test-only credentials never leave this ignored, local process.
        await admin.execute("ALTER ROLE quokka_public_reader PASSWORD '" + password + "'")
        reader = await asyncpg.connect(user="quokka_public_reader", **options)
        async with reader.transaction(isolation="repeatable_read", readonly=True):
            result = await audit_public_reader(reader)
            if not result.passed:
                print("Restricted-role preflight findings:", result.findings, flush=True)
            assert result.passed, result.findings
            await verify_fixture_visibility(reader)
        print("PASS: migration rollback, restricted SCRAM login, metadata and fixture RLS", flush=True)
        await check_catalog_sql(admin, reader)
        # Supabase extension views can have PUBLIC SELECT while their schema is
        # inaccessible. Audit effective access, never grant schema access to pass.
        await admin.execute("CREATE SCHEMA hidden_diagnostics; CREATE TABLE hidden_diagnostics.sample(id integer); GRANT SELECT ON hidden_diagnostics.sample TO PUBLIC")
        async with reader.transaction(readonly=True):
            assert (await audit_public_reader(reader)).passed
        await admin.execute("GRANT USAGE ON SCHEMA hidden_diagnostics TO quokka_public_reader")
        async with reader.transaction(readonly=True):
            findings = (await audit_public_reader(reader)).findings
            assert "UNEXPECTED_COLUMN_READ" in findings and "TABLE_WIDE_SELECT_ALLOWED" in findings
        await admin.execute("REVOKE USAGE ON SCHEMA hidden_diagnostics FROM quokka_public_reader")
        print("PASS: schema USAGE combines with table grants; reachable extra schema is denied",flush=True)
        for statement in (
            "INSERT INTO public.stores(id,name,category_code) VALUES (gen_random_uuid(),'synthetic','fixture-food')",
            "UPDATE public.stores SET name = 'synthetic'",
            "DELETE FROM public.stores", "TRUNCATE public.stores",
            "CREATE TABLE public.unauthorized_test(id integer)",
            "SET ROLE postgres", "SET ROLE service_role",
        ):
            try:
                async with reader.transaction(readonly=False):
                    # asyncpg False omits READ ONLY rather than overriding the
                    # role's default; prove GRANT denial independently of it.
                    await reader.execute("SET TRANSACTION READ WRITE")
                    await reader.execute(statement)
            except asyncpg.InsufficientPrivilegeError:
                continue
            raise AssertionError("Forbidden write or escalation was permitted")
        print("PASS: write/DDL/TRUNCATE/role escalation denied in read-write transactions", flush=True)
        old = await admin.fetchval("SELECT version FROM public.public_read_catalog")
        await admin.execute("UPDATE public.store_categories SET name = '가상 변경' WHERE code = 'fixture-food'")
        assert await admin.fetchval("SELECT version FROM public.public_read_catalog") != old
        await admin.execute("UPDATE public.stores SET is_public = false WHERE id = '00000000-0000-4000-8000-000000000001'")
        for table in ("stores", "menus", "business_sessions"):
            assert not await reader.fetch(f"SELECT id FROM public.{table}")
        await admin.execute("UPDATE public.stores SET is_public = true WHERE id = '00000000-0000-4000-8000-000000000001'")
        print("PASS: catalog invalidation and parent revocation across new requests", flush=True)
        for statement in (
            "UPDATE public.menus SET price = -1",
            "UPDATE public.business_sessions SET end_at = start_at",
            "UPDATE public.business_sessions SET latitude = 0, longitude = NULL",
        ):
            try:
                async with admin.transaction():
                    await admin.execute(statement)
            except asyncpg.CheckViolationError:
                continue
            raise AssertionError("Invalid price, interval or coordinate pair was accepted")
        print("PASS: price/interval/coordinate constraints and seed guard",flush=True)
        # Later repetitions must fail without adopting existing objects or rows.
        for sql, error_type in ((migration, asyncpg.DuplicateObjectError), (seed, asyncpg.UniqueViolationError)):
            try:
                await admin.execute(sql)
            except error_type:
                await admin.execute("ROLLBACK")
            else:
                raise AssertionError("Conflicting reapplication was accepted")
        print("PASS: migration/seed collisions fail without overwriting existing data", flush=True)
        await check_sql_http_source(admin, options)
        await check_development_factory(admin, options, certificate)
    finally:
        if reader is not None:
            await reader.close()
        await admin.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, required=True)
    args = parser.parse_args()
    binary = args.bin_dir.resolve()
    suffix = ".exe" if os.name == "nt" else ""
    initdb, pgctl = binary / ("initdb" + suffix), binary / ("pg_ctl" + suffix)
    if not initdb.is_file() or not pgctl.is_file():
        parser.error("Existing initdb/pg_ctl binaries are required")
    artifacts = ROOT / "backend/.venv"
    artifacts.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="public-read-pg-", dir=artifacts)).resolve()
    assert folder.is_relative_to(artifacts.resolve())
    data, logfile, pwfile = folder / "data", folder / "postgres.log", folder / "password"
    password = secrets.token_hex(32)
    pwfile.write_text(password, encoding="ascii")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    started = False

    def command(arguments):
        # A Windows postmaster can inherit pipe handles from pg_ctl. File output
        # avoids waiting for EOF from the long-lived server after pg_ctl exits.
        with (folder / "commands.log").open("ab") as output:
            result = subprocess.run([str(x) for x in arguments], stdout=output, stderr=output,
                creationflags=flags, timeout=30)
        if result.returncode:
            # Never print raw server output or command arguments containing secrets.
            raise RuntimeError("LOCAL_POSTGRES_COMMAND_FAILED")

    try:
        command([initdb, "-D", data, "-U", "postgres", "--auth-host=scram-sha-256", "--auth-local=trust",
                 "--pwfile", pwfile, "--encoding=UTF8", "--no-locale"])
        print("Temporary PostgreSQL cluster initialized.", flush=True)
        pwfile.unlink()
        certificate = create_local_tls_material(folder)
        with (data / "postgresql.conf").open("a", encoding="utf-8") as configuration:
            configuration.write("\nssl = on\nssl_cert_file = '" + certificate.as_posix().replace("'", "''")
                + "'\nssl_key_file = '" + (folder / "server.key").as_posix().replace("'", "''") + "'\n")
        started = True  # Always attempt cleanup if startup partly succeeds.
        command([pgctl, "-D", data, "-l", logfile, "-w", "-t", "15", "-o", f"-h 127.0.0.1 -p {port}", "start"])
        print("Temporary PostgreSQL listening on localhost only.", flush=True)
        asyncio.run(run_database_checks(port, password, certificate))
        return 0
    except Exception as error:
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        print("Local PostgreSQL verification failed:", type(error).__name__,
              [(Path(frame.filename).name, frame.lineno) for frame in frames[-3:]], flush=True)
        return 1
    finally:
        try:
            if pwfile.exists():
                pwfile.unlink()
            if started:
                command([pgctl, "-D", data, "-w", "-t", "15", "stop", "-m", "fast"])
                print("Temporary localhost PostgreSQL stopped.", flush=True)
        finally:
            # Even a failed stop must not skip temporary TLS key cleanup.
            private_key = folder / "server.key"
            if private_key.exists():
                private_key.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
