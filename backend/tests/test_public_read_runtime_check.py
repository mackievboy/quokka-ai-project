"""Explicit profile preparation without real credentials, DB or HTTP sockets."""

import base64
import importlib.util
import io
import os
from pathlib import Path
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.core.config import ConfigurationError, load_cursor_settings, load_database_settings
from app.security.public_read_db import DEVELOPMENT_PROJECT_REF, READER

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_public_read_runtime.py"
spec = importlib.util.spec_from_file_location("runtime_check", SCRIPT)
runtime_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime_check)


class RuntimeProfileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.database = self.root / "database.env"
        self.cursor = self.root / "cursor.env"
        self.uri = f"postgresql://{READER}:synthetic%24password@db.{DEVELOPMENT_PROJECT_REF}.supabase.co/postgres"
        self.database.write_text("DATABASE_URL=" + self.uri + "\nDATABASE_SSL_ROOT_CERT=certs/public.crt\nUNRELATED_SECRET=synthetic-ignored\n", encoding="utf-8")
        self.cursor.write_text("PUBLIC_READ_CURSOR_KEY_BASE64=" + base64.b64encode(b"synthetic-independent-cursor-key!!").decode("ascii")
            + "\nPUBLIC_READ_CURSOR_ENVIRONMENT=local-test\nPUBLIC_READ_CURSOR_KEY_VERSION=v1\n", encoding="utf-8")

    def test_explicit_profiles_replace_inherited_admin_and_cursor_without_interpolation(self):
        original = dict(os.environ)
        environment = runtime_check.prepare_environment(self.database, self.cursor, {
            "PATH": "synthetic-path", "DATABASE_URL": "synthetic-admin",
            "DATABASE_COMMAND_TIMEOUT_SECONDS": "999", "PUBLIC_READ_CURSOR_KEY_BASE64": "synthetic-wrong-key",
        })
        self.assertEqual(environment["DATABASE_URL"], self.uri)
        self.assertEqual(environment["PATH"], "synthetic-path")
        self.assertNotIn("UNRELATED_SECRET", environment)
        self.assertNotIn("DATABASE_COMMAND_TIMEOUT_SECONDS", environment)
        self.assertEqual(Path(environment["DATABASE_SSL_ROOT_CERT"]), self.root / "certs/public.crt")
        self.assertEqual(load_database_settings(None, environment).user, READER)
        self.assertEqual(load_cursor_settings(None, environment).environment, "local-test")
        self.assertTrue(dict(os.environ) == original, "The caller's environment changed.")

    def test_missing_or_same_profiles_are_rejected(self):
        for database, cursor in ((self.database, self.database), (self.root / "missing", self.cursor)):
            with self.subTest(database=database), self.assertRaises(ConfigurationError):
                runtime_check.prepare_environment(database, cursor, {})

    def test_wrong_project_or_admin_login_is_rejected_before_factory(self):
        for uri in (self.uri.replace(READER, "postgres"), self.uri.replace(DEVELOPMENT_PROJECT_REF, "other-project")):
            self.database.write_text("DATABASE_URL=" + uri, encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                runtime_check.prepare_environment(self.database, self.cursor, {})

    def test_cursor_file_cannot_fall_back_to_parent_process_key(self):
        self.cursor.write_text("PUBLIC_READ_CURSOR_ENVIRONMENT=local-test\n", encoding="utf-8")
        with self.assertRaises(ConfigurationError):
            runtime_check.prepare_environment(self.database, self.cursor, {
                "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(b"parent-process-key" * 3).decode("ascii"),
                "PUBLIC_READ_CURSOR_KEY_VERSION": "v1",
            })

    def test_environment_is_restored_after_failure(self):
        original = dict(os.environ)
        with self.assertRaises(RuntimeError):
            with runtime_check.process_environment({"SYNTHETIC_RUNTIME": "on"}):
                self.assertEqual(dict(os.environ), {"SYNTHETIC_RUNTIME": "on"})
                raise RuntimeError("synthetic failure")
        self.assertTrue(dict(os.environ) == original, "The caller's environment was not restored.")

    def test_cli_failure_prints_fixed_code_without_exception_or_secret(self):
        output = io.StringIO()
        with patch.object(runtime_check, "prepare_environment", side_effect=RuntimeError("synthetic-password")), patch("sys.stdout", output):
            result = runtime_check.main(["--database-env-file", str(self.database), "--cursor-env-file", str(self.cursor)])
        self.assertEqual(result, 1)
        self.assertNotIn("synthetic-password", output.getvalue())
        self.assertIn("DEVELOPMENT_RUNTIME_VERIFICATION_FAILED", output.getvalue())

    def test_explicit_serve_launches_loopback_child_with_profiles_and_sanitized_logging(self):
        with patch.object(runtime_check.subprocess, "run") as launch:
            launch.return_value.returncode = 0
            result = runtime_check.main(["--database-env-file", str(self.database), "--cursor-env-file", str(self.cursor), "--serve"])
        self.assertEqual(result, 0)
        arguments = launch.call_args.args[0]
        self.assertIn("app.public_read_dev:create_app", arguments)
        self.assertIn("127.0.0.1", arguments)
        self.assertIn("--no-access-log", arguments)
        self.assertIn("uvicorn-log-config.json", arguments)
        self.assertNotIn(self.uri, " ".join(arguments))
        self.assertEqual(launch.call_args.kwargs["env"]["DATABASE_URL"], self.uri)

    def test_client_tls_diagnostic_requires_verified_certificate_and_hostname(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        context = ssl.create_default_context()
        tls = SimpleNamespace(context=context, version=lambda: "TLSv1.3")
        connection._transport.get_extra_info.return_value = tls
        self.assertTrue(runtime_check.verified_client_tls(connection))
        connection._transport.get_extra_info.return_value = None
        self.assertFalse(runtime_check.verified_client_tls(connection))
        connection._transport.get_extra_info.return_value = tls
        context.check_hostname = False
        self.assertFalse(runtime_check.verified_client_tls(connection))
        context.verify_mode = ssl.CERT_NONE
        self.assertFalse(runtime_check.verified_client_tls(connection))
