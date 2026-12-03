"""Development app assembly with synthetic settings/pools; never read .env or connect."""

import asyncio
import importlib
import logging
import traceback
import unittest
from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import asyncpg
from fastapi.testclient import TestClient

from app import main, public_read_dev as dev
from app.core.config import ConfigurationError, CursorSettings, load_database_settings
from app.core.database import DatabaseConnectionError
from app.security.public_read_db import DEVELOPMENT_PROJECT_REF, RoleAudit
from app.services.public_read_source import PublicReadRuntime, ReadSourceUnavailable
from app.services.public_read_sql import SQLPublicReadReader, SQLPublicReadSource
from test_database import fake_pool
from test_public_read_api import menu, snapshot, store


class DevelopmentSetup:
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.settings = load_database_settings(None, {
            "DATABASE_URL": f"postgresql://quokka_public_reader:synthetic-password@db.{DEVELOPMENT_PROJECT_REF}.supabase.co/postgres",
        })
        self.pool, self.connection, self.lease, self.transaction = fake_pool()
        self.log_settings = self.stack.enter_context(patch.object(dev, "load_log_level", return_value=logging.INFO))
        self.stack.enter_context(patch.object(dev, "configure_logging"))
        self.db_settings = self.stack.enter_context(patch.object(dev, "load_database_settings", return_value=self.settings))
        self.cursor_settings = self.stack.enter_context(patch.object(dev, "load_cursor_settings",
            return_value=CursorSettings(b"synthetic-dev-cursor-key" * 2, "test", "v1")))
        self.opened = self.stack.enter_context(patch.object(dev, "open_database", AsyncMock(return_value=self.pool)))
        self.audit = self.stack.enter_context(patch.object(dev, "audit_public_reader", AsyncMock(return_value=RoleAudit(()))))


class DevelopmentApplicationTests(DevelopmentSetup, unittest.TestCase):
    def test_factory_has_no_io_and_default_app_stays_health_only(self):
        app = dev.create_app()
        for loader in (self.log_settings, self.db_settings, self.cursor_settings):
            loader.assert_not_called()
        self.opened.assert_not_awaited()
        self.assertIn("/stores", app.openapi()["paths"])
        self.assertNotIn("/stores", main.create_app().openapi()["paths"])
        with TestClient(app) as client:
            runtime = app.state.public_read_runtime
            self.assertIsInstance(runtime, PublicReadRuntime)
            self.assertIsInstance(runtime.source, SQLPublicReadSource)
            self.assertIs(runtime.source.pool, self.pool)
            self.assertIs(app.state.db_pool, self.pool)
            self.assertIsNotNone(runtime.cursor_codec.clock().utcoffset())
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            self.pool.close.assert_not_awaited()
        self.pool.close.assert_awaited_once()
        self.pool.terminate.assert_not_called()
        self.assertIsNone(app.state.public_read_runtime)
        self.assertIsNone(app.state.db_pool)
        for loader in (self.log_settings, self.db_settings, self.cursor_settings):
            loader.assert_called_once_with(env_file=None)
        self.connection.transaction.assert_called_once_with(isolation="repeatable_read", readonly=True)
        self.audit.assert_awaited_once_with(self.connection)
        self.lease.__aexit__.assert_awaited_once()

    def test_without_running_lifespan_or_after_shutdown_requests_are_safe_503(self):
        app = dev.create_app()
        for ready_once in (False, True):
            if ready_once:
                with TestClient(app):
                    pass
            # No context manager on TestClient: intentionally skip lifespan.
            client = TestClient(app)
            try:
                for path in ("/stores", f"/stores/{UUID(int=1)}", f"/stores/{UUID(int=1)}/menus"):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
                    self.assertEqual(response.headers["cache-control"], "no-store")
            finally:
                client.close()

    def test_missing_settings_fail_before_open_and_do_not_expose_values(self):
        for loader in (self.db_settings, self.cursor_settings):
            with self.subTest(loader=loader):
                loader.side_effect = ConfigurationError("Required development settings are missing.")
                app = dev.create_app()
                with self.assertRaises(ConfigurationError), self.assertLogs("app.public_read_dev", level="ERROR"):
                    with TestClient(app):
                        self.fail("Invalid configuration must not serve requests.")
                self.assertIsNone(app.state.public_read_runtime)
                self.opened.assert_not_awaited()
                loader.side_effect = None

    def test_wrong_development_project_fails_before_connecting(self):
        self.db_settings.return_value = replace(self.settings, host="db.other-project.invalid")
        with self.assertRaises(ConfigurationError):
            with TestClient(dev.create_app()):
                pass
        self.opened.assert_not_awaited()

    def test_connection_failure_is_sanitized_and_has_no_ready_runtime(self):
        self.opened.side_effect = DatabaseConnectionError("synthetic-password")
        app = dev.create_app()
        with self.assertLogs("app.public_read_dev", level="ERROR") as logs:
            with self.assertRaises(DatabaseConnectionError) as caught:
                with TestClient(app):
                    pass
        self.assertNotIn("synthetic-password", "".join(traceback.format_exception(caught.exception)))
        self.assertNotIn("synthetic-password", "".join(logs.output))
        self.assertIsNone(app.state.db_pool)
        self.assertIsNone(app.state.public_read_runtime)
        self.pool.close.assert_not_awaited()  # open_database owns partial initialization.

    def test_failed_role_audit_or_raw_driver_error_releases_pool_and_masks_details(self):
        for failure in (RoleAudit(("RESTRICTED_LOGIN_REQUIRED",)), asyncpg.PostgresError("synthetic-password SQL")):
            with self.subTest(failure=type(failure).__name__):
                self.pool.close.reset_mock()
                self.audit.return_value = failure
                self.audit.side_effect = failure if isinstance(failure, Exception) else None
                app = dev.create_app()
                with self.assertLogs("app.public_read_dev", level="ERROR") as logs:
                    with self.assertRaises(DatabaseConnectionError) as caught:
                        with TestClient(app):
                            pass
                self.assertNotIn("synthetic-password", "".join(traceback.format_exception(caught.exception)))
                self.assertNotIn("synthetic-password", "".join(logs.output))
                self.assertIsNone(app.state.public_read_runtime)
                self.pool.close.assert_awaited_once()

    def test_restart_and_instances_have_separate_runtimes_without_duplicate_routes(self):
        first, second = dev.create_app(), dev.create_app()
        second_pool, *_ = fake_pool()
        self.opened.side_effect = [self.pool, second_pool, self.pool]
        initial_routes = len(first.routes)
        with TestClient(first), TestClient(second):
            runtime = first.state.public_read_runtime
            self.assertIsNot(runtime, second.state.public_read_runtime)
            self.assertIs(first.state.db_pool, self.pool)
            self.assertIs(second.state.db_pool, second_pool)
        with TestClient(first):
            self.assertIsNot(first.state.public_read_runtime, runtime)
            self.assertEqual(len(first.routes), initial_routes)
        self.assertEqual(self.pool.close.await_count, 2)
        second_pool.close.assert_awaited_once()

    def test_invalid_programmatic_timeout_is_rejected_before_settings_or_pool(self):
        for value in (True, 0, -1, float("inf"), float("nan"), "5"):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                dev.create_app(source_timeout=value)
        self.db_settings.assert_not_called()
        self.opened.assert_not_awaited()


class DevelopmentCancellationTests(DevelopmentSetup, unittest.IsolatedAsyncioTestCase):
    async def test_startup_audit_timeout_returns_lease_and_closes_pool(self):
        self.db_settings.return_value = replace(self.settings, connect_timeout=0.02)
        async def blocked(_connection):
            await asyncio.Event().wait()
        self.audit.side_effect = blocked
        app = dev.create_app()
        with self.assertRaises(DatabaseConnectionError):
            async with app.router.lifespan_context(app):
                self.fail("Startup must time out.")
        self.lease.__aexit__.assert_awaited_once()
        self.transaction.__aexit__.assert_awaited_once()
        self.pool.close.assert_awaited_once()
        self.assertIsNone(app.state.public_read_runtime)

    async def test_startup_cancellation_propagates_and_cleans_resources(self):
        entered = asyncio.Event()
        async def blocked(_connection):
            entered.set()
            await asyncio.Event().wait()
        self.audit.side_effect = blocked
        app = dev.create_app()
        async def start():
            async with app.router.lifespan_context(app):
                self.fail("Startup must be cancelled.")
        task = asyncio.create_task(start())
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.lease.__aexit__.assert_awaited_once()
        self.transaction.__aexit__.assert_awaited_once()
        self.pool.close.assert_awaited_once()
        self.assertIsNone(app.state.public_read_runtime)

    async def test_shutdown_cancellation_terminates_pool_and_revokes_runtime(self):
        entered = asyncio.Event()
        async def blocked_close():
            entered.set()
            await asyncio.Event().wait()
        self.pool.close.side_effect = blocked_close
        app = dev.create_app()
        async def run():
            async with app.router.lifespan_context(app):
                self.assertIsNotNone(app.state.public_read_runtime)
        task = asyncio.create_task(run())
        await asyncio.wait_for(entered.wait(), 1)
        self.assertIsNone(app.state.public_read_runtime)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.pool.terminate.assert_called_once()


class DevelopmentImportTests(unittest.TestCase):
    def test_import_does_not_read_settings_open_pool_or_construct_development_app(self):
        try:
            with (
                patch("app.core.config.load_database_settings") as database,
                patch("app.core.config.load_cursor_settings") as cursor,
                patch("app.core.config.load_log_level") as log_level,
                patch("app.core.database.open_database", AsyncMock()) as opened,
            ):
                importlib.reload(dev)
                database.assert_not_called()
                cursor.assert_not_called()
                log_level.assert_not_called()
                opened.assert_not_awaited()
                self.assertFalse(hasattr(dev, "app"))
        finally:
            importlib.reload(dev)


class DevelopmentHTTPTests(DevelopmentSetup, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch("app.services.public_read_sql.audit_public_reader", AsyncMock(return_value=RoleAudit(()))))
        self.data = snapshot([store(1, menus=(menu(1, price=0), menu(2, price=None))), store(2)])
        self.visible = True
        async def prepare(reader):
            reader.metadata = replace(self.data, stores=())
            reader.parent_exists = self.visible and any(s.id == reader.request.store_id for s in self.data.stores)
        async def read_snapshot(reader, position):
            data = self.data
            if reader.request.store_id is not None:
                return replace(data, stores=tuple(s for s in data.stores if s.id == reader.request.store_id))
            return data
        async def read_menus(reader, position):
            return self.data.stores[0].menus
        self.stack.enter_context(patch.object(SQLPublicReadReader, "prepare", prepare))
        self.stack.enter_context(patch.object(SQLPublicReadReader, "snapshot", read_snapshot))
        self.stack.enter_context(patch.object(SQLPublicReadReader, "menus", read_menus))
        # No synthetic schedule depends on wall-clock dates in this assembly test.
        self.data = replace(self.data, stores=tuple(replace(s, sessions=()) for s in self.data.stores))

    def test_real_router_source_and_codec_preserve_dto_cursor_errors_and_pool_release(self):
        app = dev.create_app()
        with TestClient(app) as client:
            first = client.get("/stores?limit=1")
            self.assertEqual(first.status_code, 200)
            self.assertIsNotNone(first.json()["next_cursor"])
            self.assertIsNone(first.json()["items"][0]["is_open"])
            self.assertIsNone(first.json()["items"][0]["thumbnail_url"])
            second = client.get("/stores", params={"limit": 1, "cursor": first.json()["next_cursor"]})
            self.assertEqual(second.status_code, 200)
            self.assertNotEqual(first.json()["items"][0]["id"], second.json()["items"][0]["id"])
            path = f"/stores/{UUID(int=1)}"
            self.assertEqual(client.get(path).json()["item"]["id"], str(UUID(int=1)))
            menus = client.get(path + "/menus").json()["items"]
            self.assertEqual([m["price"] for m in menus], [0, None])
            self.assertIs(menus[0]["is_sold_out"], False)
            self.assertEqual(client.get("/stores?cursor=invalid").json()["error"]["code"], "INVALID_CURSOR")
            self.assertEqual(client.get("/stores?limit=101").json()["error"]["code"], "INVALID_QUERY")
            self.visible = False
            response = client.get(path + "/menus?cursor=invalid")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "STORE_NOT_FOUND")
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.lease.__aenter__.await_count, self.lease.__aexit__.await_count)
        self.assertEqual(self.transaction.__aenter__.await_count, self.transaction.__aexit__.await_count)
        self.pool.close.assert_awaited_once()

    def test_request_role_rejection_is_503_without_losing_pool_or_exposing_details(self):
        with TestClient(dev.create_app()) as client:
            with patch("app.services.public_read_sql.audit_public_reader", AsyncMock(return_value=RoleAudit(("RESTRICTED_LOGIN_REQUIRED",)))):
                response = client.get("/stores")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
            self.assertNotIn("RESTRICTED_LOGIN_REQUIRED", response.text)
            self.assertEqual(client.get("/stores").status_code, 200)
        self.assertEqual(self.lease.__aenter__.await_count, self.lease.__aexit__.await_count)

    def test_http_source_timeout_returns_safe_503_releases_lease_and_can_retry(self):
        cancelled = False
        async def blocked(reader, position):
            nonlocal cancelled
            try:
                await asyncio.Event().wait()
            finally:
                cancelled = True
        with TestClient(dev.create_app(source_timeout=0.02)) as client:
            with patch.object(SQLPublicReadReader, "snapshot", blocked):
                response = client.get("/stores")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertTrue(cancelled)
            self.assertEqual(self.lease.__aenter__.await_count, self.lease.__aexit__.await_count)
            self.assertEqual(client.get("/stores").status_code, 200)

    def test_http_unexpected_source_error_remains_sanitized_500(self):
        with TestClient(dev.create_app()) as client:
            with patch.object(SQLPublicReadReader, "snapshot", AsyncMock(side_effect=RuntimeError("synthetic-password SQL"))):
                response = client.get("/stores")
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()["error"]["code"], "INTERNAL_ERROR")
            self.assertNotIn("synthetic-password", response.text)
            self.assertNotIn("SQL", response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.lease.__aenter__.await_count, self.lease.__aexit__.await_count)
