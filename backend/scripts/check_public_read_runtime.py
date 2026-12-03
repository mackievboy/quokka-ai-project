"""Explicit development profiles: verify the real factory without opening an HTTP socket."""

import argparse
import asyncio
import base64
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import asyncpg
import httpx
from dotenv import dotenv_values

from app.core.config import ConfigurationError, load_cursor_settings, load_database_settings
from app.public_read_dev import create_app
from app.security.public_read_db import (DEVELOPMENT_PROJECT_REF, READER,
    matches_development_project, verify_fixture_visibility)
from app.services.public_read_sql import SQLPublicReadSource

BACKEND = Path(__file__).resolve().parents[1]
PUBLIC_ID = "00000000-0000-4000-8000-000000000001"
DB_NAMES = frozenset({"DATABASE_URL", "DATABASE_SSL_ROOT_CERT", "DATABASE_POOL_MAX_SIZE",
    "DATABASE_CONNECT_TIMEOUT_SECONDS", "DATABASE_COMMAND_TIMEOUT_SECONDS"})
CURSOR_NAMES = frozenset({"PUBLIC_READ_CURSOR_KEY_BASE64", "PUBLIC_READ_CURSOR_ENVIRONMENT",
    "PUBLIC_READ_CURSOR_KEY_VERSION"})


def prepare_environment(database_file: Path, cursor_file: Path, inherited=None) -> dict[str, str]:
    """Explicit file values win; inherited admin/cursor settings cannot mix in."""
    database_file, cursor_file = database_file.resolve(), cursor_file.resolve()
    if not database_file.is_file() or not cursor_file.is_file() or database_file == cursor_file:
        raise ConfigurationError("Two existing, separate development profiles are required.")
    settings = load_database_settings(database_file, environ={})
    if (not matches_development_project(settings)
            or settings.user not in {READER, READER + "." + DEVELOPMENT_PROJECT_REF}):
        raise ConfigurationError("The designated project and restricted login are required.")
    cursor = load_cursor_settings(cursor_file, environ={})
    try:
        database_values = dotenv_values(database_file, encoding="utf-8-sig", interpolate=False)
    except (OSError, UnicodeError):
        raise ConfigurationError("The development profile could not be read.") from None
    environment = dict(os.environ if inherited is None else inherited)
    for name in DB_NAMES | CURSOR_NAMES:
        environment.pop(name, None)
    environment.update({name: database_values[name] for name in DB_NAMES if database_values.get(name)})
    if settings.ssl_root_cert is not None:
        environment["DATABASE_SSL_ROOT_CERT"] = str(settings.ssl_root_cert)
    environment.update({
        "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(cursor.secret).decode("ascii"),
        "PUBLIC_READ_CURSOR_ENVIRONMENT": cursor.environment,
        "PUBLIC_READ_CURSOR_KEY_VERSION": cursor.key_version,
    })
    return environment


@contextmanager
def process_environment(environment):
    """This single-process verifier restores its caller's environment even on failure."""
    original = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(environment)
        yield
    finally:
        os.environ.clear()
        os.environ.update(original)


def expect(response, status=200, code=None):
    if response.status_code != status or response.headers.get("cache-control") != "no-store":
        raise AssertionError("Unexpected public HTTP status or cache policy.")
    body = response.json()
    if code is not None and body.get("error", {}).get("code") != code:
        raise AssertionError("Unexpected public HTTP error classification.")
    return body


def verified_client_tls(connection):
    """Inspect this asyncpg connection's TLS hop, including pooler connections.

    pg_stat_ssl describes PostgreSQL's backend hop, which need not be this
    client's TLS connection. This diagnostic uses asyncpg 0.31's transport;
    reject absent TLS rather than accepting that backend metadata as a substitute.
    """
    tls = connection._transport.get_extra_info("ssl_object")
    return (tls is not None and tls.context.verify_mode == ssl.CERT_REQUIRED
            and tls.context.check_hostname and tls.version() is not None)


async def verify_application(application, *, admin=None):
    """Run bounded read-only checks; admin is used ONLY by the isolated local harness."""
    checks = []
    async with application.router.lifespan_context(application):
        pool = application.state.db_pool
        runtime = application.state.public_read_runtime
        async with pool.acquire(timeout=10) as connection:
            async with connection.transaction(readonly=True):
                assert verified_client_tls(connection)
                postgres_backend_ssl = await connection.fetchval("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
                assert await connection.fetchval("SELECT session_user") == READER
                await verify_fixture_visibility(connection)
        checks.append("factory_startup_restricted_tls_and_fixtures")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://in-process.invalid") as client:
            cursor, identities, list_pages = None, set(), 0
            for _ in range(100):
                params = {"limit": 5}
                if cursor:
                    params["cursor"] = cursor
                body = expect(await client.get("/stores", params=params))
                for item in body["items"]:
                    assert set(item) == {"id", "name", "category", "thumbnail_url", "is_open", "display_location", "distance_m"}
                    assert item["id"] not in identities
                    identities.add(item["id"])
                list_pages += 1
                cursor = body["next_cursor"]
                if cursor is None:
                    break
            else:
                raise AssertionError("The bounded development list walk did not terminate.")
            assert PUBLIC_ID in identities
            checks.append("bounded_list_and_cursor_walk")
            detail = expect(await client.get(f"/stores/{PUBLIC_ID}"))["item"]
            assert detail["id"] == PUBLIC_ID and detail["thumbnail_url"] is None
            first = expect(await client.get(f"/stores/{PUBLIC_ID}/menus", params={"limit": 1}))
            assert first["items"][0]["price"] == 0 and first["items"][0]["is_sold_out"] is False
            assert first["next_cursor"] is not None
            second = expect(await client.get(f"/stores/{PUBLIC_ID}/menus", params={"limit": 1, "cursor": first["next_cursor"]}))
            assert second["items"][0]["price"] is None and second["items"][0]["is_sold_out"] is True
            assert second["next_cursor"] is None
            checks.append("detail_menu_cursor_and_null_zero_false")
            for number in (2, 3, 4):
                hidden = f"00000000-0000-4000-8000-{number:012d}"
                assert hidden not in identities
                expect(await client.get(f"/stores/{hidden}"), 404, "STORE_NOT_FOUND")
                expect(await client.get(f"/stores/{hidden}/menus", params={"cursor": "invalid"}), 404, "STORE_NOT_FOUND")
            expect(await client.get("/stores", params={"cursor": "invalid"}), 400, "INVALID_CURSOR")
            expect(await client.get("/stores", params={"limit": 101}), 400, "INVALID_QUERY")
            checks.append("hidden_ineligible_deleted_and_safe_errors")

            if admin is not None:
                # Only the fresh localhost harness passes an admin connection.
                assert await admin.fetchval("SELECT inet_server_addr() = '127.0.0.1'::inet")
                await admin.execute("UPDATE public.stores SET is_public = false WHERE id = $1", UUID(PUBLIC_ID))
                try:
                    expect(await client.get(f"/stores/{PUBLIC_ID}"), 404, "STORE_NOT_FOUND")
                    expect(await client.get(f"/stores/{PUBLIC_ID}/menus", params={"cursor": first["next_cursor"]}), 404, "STORE_NOT_FOUND")
                    assert expect(await client.get("/stores", params={"q": "가상 공개 매장"}))["items"] == []
                finally:
                    await admin.execute("UPDATE public.stores SET is_public = true WHERE id = $1", UUID(PUBLIC_ID))
                expect(await client.get(f"/stores/{PUBLIC_ID}"))
                checks.append("isolated_committed_parent_revocation_and_restore")

            class SleepingSQLSource(SQLPublicReadSource):
                def __init__(self):
                    super().__init__(pool)
                    self.entered, self.finished = asyncio.Event(), asyncio.Event()

                @asynccontextmanager
                async def open(self, request):
                    async with super().open(request) as reader:
                        self.entered.set()
                        try:
                            await reader.connection.execute("SELECT pg_sleep(10)")
                            yield reader
                        finally:
                            self.finished.set()

            try:
                slow = SleepingSQLSource()
                application.state.public_read_runtime = replace(runtime, source=slow)
                expect(await client.get("/stores"), 503, "SERVICE_UNAVAILABLE")
                assert slow.entered.is_set() and slow.finished.is_set()
                application.state.public_read_runtime = runtime
                expect(await client.get("/stores", params={"limit": 1}))
                checks.append("actual_sql_timeout_503_and_pool_reuse")

                slow = SleepingSQLSource()
                application.state.public_read_runtime = replace(runtime, source=slow, source_timeout=30)
                task = asyncio.create_task(client.get("/stores"))
                try:
                    await asyncio.wait_for(slow.entered.wait(), 10)
                    await asyncio.sleep(0.05)
                finally:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                assert slow.finished.is_set()
                application.state.public_read_runtime = runtime
                expect(await client.get("/stores", params={"limit": 1}))
                async with pool.acquire(timeout=5) as connection:
                    assert await connection.fetchval("SELECT 1") == 1
                    assert not connection.is_in_transaction()
                    backend_pid = await connection.fetchval("SELECT pg_backend_pid()")
                checks.append("caller_sql_cancellation_rollback_and_pool_reuse")
            finally:
                application.state.public_read_runtime = runtime
    assert application.state.db_pool is None and application.state.public_read_runtime is None
    try:
        await pool.acquire(timeout=0.1)
    except asyncpg.InterfaceError:
        checks.append("factory_shutdown_closed_pool")
    else:
        raise AssertionError("The application pool remained open after shutdown.")
    if admin is not None:
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE pid = $1)", backend_pid)
    return {"status": "passed", "checks": checks, "list_pages": list_pages,
            "client_tls_certificate_and_hostname_verified": True, "postgres_backend_ssl": postgres_backend_ssl,
            "list_cursor_continuation_exercised": list_pages > 1,
            "revocation": "isolated_local_database" if admin is not None else "not_run_on_remote_read_only",
            "external_http_server_started": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-env-file", type=Path, required=True)
    parser.add_argument("--cursor-env-file", type=Path, required=True)
    parser.add_argument("--serve", action="store_true", help="Explicitly start the development HTTP server on loopback")
    args = parser.parse_args(argv)
    try:
        environment = prepare_environment(args.database_env_file, args.cursor_env_file)
        if args.serve:
            return subprocess.run([sys.executable, "-m", "uvicorn", "app.public_read_dev:create_app",
                "--factory", "--host", "127.0.0.1", "--port", "8000", "--log-config",
                "uvicorn-log-config.json", "--no-access-log"], cwd=BACKEND, env=environment).returncode
        # One connection proves release/reuse instead of hiding leaks with spare leases.
        environment["DATABASE_POOL_MAX_SIZE"] = "1"
        with process_environment(environment):
            result = asyncio.run(verify_application(create_app()))
        print(json.dumps(result))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:
        # Never print exception text, connection coordinates, responses or cursor material.
        print(json.dumps({"status": "failed", "category": "DEVELOPMENT_RUNTIME_VERIFICATION_FAILED"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
