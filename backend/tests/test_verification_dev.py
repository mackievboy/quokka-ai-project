"""Opt-in settings/client lifecycle checks; never read credentials or open sockets."""

from contextlib import asynccontextmanager
import importlib
from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient

from app import verification_dev as dev
from app.api.verification import PATH
from app.core.config import ConfigurationError, JwtSettings, NtsSettings
from app.main import create_app


class VerificationDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.jwt_settings = JwtSettings("https://auth.example.invalid", "authenticated", ("ES256",))
        self.nts_settings = NtsSettings("synthetic-key")
        self.verifier, self.client = object(), object()
        self.application = None

    def contexts(self, *, fail_nts=False):
        @asynccontextmanager
        async def verifier(settings):
            self.assertIs(settings, self.jwt_settings)
            self.events.append("jwt-open")
            try:
                yield self.verifier
            finally:
                if self.application is not None:
                    self.assertIsNone(self.application.state.verification_runtime)
                self.events.append("jwt-close")

        @asynccontextmanager
        async def client(settings):
            self.assertIs(settings, self.nts_settings)
            self.events.append("nts-open")
            if fail_nts:
                raise RuntimeError("synthetic-private-client-detail")
            try:
                yield self.client
            finally:
                if self.application is not None:
                    self.assertIsNone(self.application.state.verification_runtime)
                self.events.append("nts-close")
        return verifier, client

    def test_import_factory_and_default_app_do_not_read_settings_or_activate_route(self):
        with (patch("app.core.config.load_jwt_settings") as jwt_settings,
              patch("app.core.config.load_nts_settings") as nts_settings):
            importlib.reload(dev)
            app = dev.create_app()
            self.assertIsNone(app.state.verification_runtime)
            jwt_settings.assert_not_called()
            nts_settings.assert_not_called()
        self.assertNotIn(PATH, create_app().openapi()["paths"])

    def test_process_settings_only_clients_shared_and_runtime_revoked_before_cleanup(self):
        verifier, client = self.contexts()
        with (patch.object(dev, "load_log_level", return_value=30) as log_settings,
              patch.object(dev, "load_jwt_settings", return_value=self.jwt_settings) as jwt_settings,
              patch.object(dev, "load_nts_settings", return_value=self.nts_settings) as nts_settings,
              patch.object(dev, "jwt_verifier", verifier), patch.object(dev, "NtsClient", client)):
            app = dev.create_app()
            self.application = app
            with TestClient(app) as http:
                current = app.state.verification_runtime
                self.assertIs(current.verifier, self.verifier)
                self.assertIs(current.client, self.client)
                self.assertEqual(current.deadline_seconds, 12)
                self.assertEqual(http.get("/health").json(), {"status": "ok"})
                self.assertIs(app.state.verification_runtime, current)
                self.assertFalse(hasattr(app.state, "db_pool"))
            self.assertIsNone(app.state.verification_runtime)
            self.assertEqual(self.events, ["jwt-open", "nts-open", "nts-close", "jwt-close"])
            for loader in (log_settings, jwt_settings, nts_settings):
                loader.assert_called_once_with(env_file=None)

    def test_missing_configuration_fails_startup_without_client_creation(self):
        with (patch.object(dev, "load_log_level", return_value=30),
              patch.object(dev, "load_jwt_settings", side_effect=ConfigurationError("Missing safe settings.")),
              patch.object(dev, "jwt_verifier") as verifier, patch.object(dev, "NtsClient") as client):
            app = dev.create_app()
            with self.assertRaises(ConfigurationError), TestClient(app):
                self.fail("Invalid settings must fail startup.")
            self.assertIsNone(app.state.verification_runtime)
            verifier.assert_not_called()
            client.assert_not_called()

    def test_partial_startup_failure_closes_previously_open_client_safely(self):
        verifier, client = self.contexts(fail_nts=True)
        with (patch.object(dev, "load_log_level", return_value=30),
              patch.object(dev, "load_jwt_settings", return_value=self.jwt_settings),
              patch.object(dev, "load_nts_settings", return_value=self.nts_settings),
              patch.object(dev, "jwt_verifier", verifier), patch.object(dev, "NtsClient", client)):
            app = dev.create_app()
            with self.assertRaises(RuntimeError) as caught, TestClient(app):
                self.fail("Partial initialization must fail.")
            self.assertNotIn("synthetic-private-client-detail", str(caught.exception))
            self.assertEqual(self.events, ["jwt-open", "nts-open", "jwt-close"])
            self.assertIsNone(app.state.verification_runtime)

    def test_runtime_is_unavailable_before_lifespan_and_apps_do_not_share_it(self):
        first, second = dev.create_app(), dev.create_app()
        http = TestClient(first)  # Deliberately no lifespan context.
        try:
            response = http.post(PATH, json={})
        finally:
            http.close()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "VERIFICATION_UNAVAILABLE")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIsNone(second.state.verification_runtime)
