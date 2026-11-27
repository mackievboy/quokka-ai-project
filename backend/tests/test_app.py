"""FastAPI lifecycle checks with fake settings and no external connections."""

import importlib
import logging
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app import main
from app.core.config import ConfigurationError
from app.core.database import DatabaseConnectionError


class ApplicationLifecycleTests(unittest.TestCase):
    def setUp(self):
        # Keep all lifecycle tests independent of the real local env file.
        self.log_config = patch.object(main, "load_log_level", return_value=logging.INFO)
        self.log_config.start()
        self.addCleanup(self.log_config.stop)

    def test_health_and_pool_lifetime(self):
        settings = MagicMock(connect_timeout=7.0)
        pool = object()
        with (
            patch.object(main, "load_database_settings", return_value=settings),
            patch.object(main, "open_database", AsyncMock(return_value=pool)) as opened,
            patch.object(main, "close_database", AsyncMock()) as closed,
        ):
            application = main.create_app()
            with TestClient(application) as client:
                self.assertIs(application.state.db_pool, pool)
                response = client.get("/health")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"status": "ok"})
                opened.assert_awaited_once_with(settings)
                closed.assert_not_awaited()
            closed.assert_awaited_once_with(pool, 7.0)
            self.assertIsNone(application.state.db_pool)

    def test_invalid_configuration_prevents_startup(self):
        with (
            patch.object(main, "load_database_settings", side_effect=ConfigurationError("Invalid configuration.")),
            patch.object(main, "open_database", AsyncMock()) as opened,
        ):
            with self.assertRaises(ConfigurationError):
                with TestClient(main.create_app()):
                    self.fail("Startup must fail before serving requests.")
            opened.assert_not_awaited()

    def test_database_failure_prevents_startup_without_claiming_readiness(self):
        with (
            patch.object(main, "load_database_settings", return_value=MagicMock()),
            patch.object(main, "open_database", AsyncMock(side_effect=DatabaseConnectionError("Connection failed."))),
        ):
            application = main.create_app()
            with self.assertRaises(DatabaseConnectionError):
                with TestClient(application):
                    self.fail("Startup must fail before serving requests.")
            self.assertIsNone(application.state.db_pool)

    def test_import_does_not_read_configuration_or_connect(self):
        with (
            patch("app.core.config.load_database_settings") as settings,
            patch("app.core.config.load_log_level") as log_level,
            patch("app.core.database.open_database", AsyncMock()) as opened,
        ):
            importlib.reload(main)
            settings.assert_not_called()
            log_level.assert_not_called()
            opened.assert_not_awaited()
        # Restore real module references after the patched import.
        importlib.reload(main)

    def test_app_instances_do_not_share_pools(self):
        first, second = main.create_app(), main.create_app()
        pools = [object(), object()]
        with (
            patch.object(main, "load_database_settings", return_value=MagicMock(connect_timeout=1.0)),
            patch.object(main, "open_database", AsyncMock(side_effect=pools)),
            patch.object(main, "close_database", AsyncMock()),
        ):
            with TestClient(first), TestClient(second):
                self.assertIs(first.state.db_pool, pools[0])
                self.assertIs(second.state.db_pool, pools[1])
        self.assertIsNone(first.state.db_pool)
        self.assertIsNone(second.state.db_pool)

    def test_factory_does_not_read_environment_or_open_database(self):
        with (
            patch.object(main, "load_database_settings") as settings,
            patch.object(main, "open_database", AsyncMock()) as opened,
        ):
            first, second = main.create_app(), main.create_app()
        self.assertIsNot(first, second)
        settings.assert_not_called()
        opened.assert_not_awaited()

    def test_startup_logs_error_category_without_raw_exception(self):
        with (
            patch.object(main, "load_database_settings", return_value=MagicMock()),
            patch.object(main, "open_database", AsyncMock(side_effect=DatabaseConnectionError("fake_password"))),
            self.assertLogs("app.main", level="ERROR") as logs,
        ):
            with self.assertRaises(DatabaseConnectionError):
                with TestClient(main.create_app()):
                    self.fail("Startup must fail.")
        self.assertIn("database connection error", "".join(logs.output))
        self.assertNotIn("fake_password", "".join(logs.output))

    def test_invalid_log_level_prevents_database_initialization(self):
        with (
            patch.object(main, "load_log_level", side_effect=ConfigurationError("Invalid LOG_LEVEL.")),
            patch.object(main, "open_database", AsyncMock()) as opened,
        ):
            with self.assertRaises(ConfigurationError):
                with TestClient(main.create_app()):
                    self.fail("Startup must fail.")
        opened.assert_not_awaited()
