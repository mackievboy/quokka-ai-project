"""FastAPI lifecycle checks with fake settings and no external connections."""

import importlib
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app import main
from app.core.config import ConfigurationError
from app.core.database import DatabaseConnectionError


class ApplicationLifecycleTests(unittest.TestCase):
    def test_health_and_pool_lifetime(self):
        settings = MagicMock(connect_timeout=7.0)
        pool = object()
        with (
            patch.object(main, "load_database_settings", return_value=settings),
            patch.object(main, "open_database", AsyncMock(return_value=pool)) as opened,
            patch.object(main, "close_database", AsyncMock()) as closed,
        ):
            with TestClient(main.app) as client:
                self.assertIs(main.app.state.db_pool, pool)
                response = client.get("/health")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"status": "ok"})
                opened.assert_awaited_once_with(settings)
                closed.assert_not_awaited()
            closed.assert_awaited_once_with(pool, 7.0)
            self.assertIsNone(main.app.state.db_pool)

    def test_invalid_configuration_prevents_startup(self):
        with (
            patch.object(main, "load_database_settings", side_effect=ConfigurationError("Invalid configuration.")),
            patch.object(main, "open_database", AsyncMock()) as opened,
        ):
            with self.assertRaises(ConfigurationError):
                with TestClient(main.app):
                    self.fail("Startup must fail before serving requests.")
            opened.assert_not_awaited()

    def test_database_failure_prevents_startup_without_claiming_readiness(self):
        with (
            patch.object(main, "load_database_settings", return_value=MagicMock()),
            patch.object(main, "open_database", AsyncMock(side_effect=DatabaseConnectionError("Connection failed."))),
        ):
            with self.assertRaises(DatabaseConnectionError):
                with TestClient(main.app):
                    self.fail("Startup must fail before serving requests.")
            self.assertIsNone(main.app.state.db_pool)

    def test_import_does_not_read_configuration_or_connect(self):
        with (
            patch("app.core.config.load_database_settings") as settings,
            patch("app.core.database.open_database", AsyncMock()) as opened,
        ):
            importlib.reload(main)
            settings.assert_not_called()
            opened.assert_not_awaited()
        # Restore real module references after the patched import.
        importlib.reload(main)
