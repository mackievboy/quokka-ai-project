"""Configuration boundaries using only fake credentials and temporary env files."""

import logging
import tempfile
import traceback
import unittest
from pathlib import Path

from app.core.config import ConfigurationError, load_database_settings, load_log_level

FAKE_URI = "postgresql://fake_user:fake_password@db.example.invalid:5432/fake_db"


class DatabaseConfigurationTests(unittest.TestCase):
    def settings(self, **overrides):
        return load_database_settings(None, {"DATABASE_URL": FAKE_URI, **overrides})

    def test_requires_connection_uri_without_leaking_input(self):
        for value in ("", " ", "not-a-uri", "https://example.invalid/fake_password"):
            with self.subTest(value=value):
                with self.assertRaises(ConfigurationError) as caught:
                    self.settings(DATABASE_URL=value)
                self.assertNotIn("fake_password", str(caught.exception))

    def test_requires_credentials_host_database_and_valid_port(self):
        invalid = (
            "postgresql://db.example.invalid/fake_db",
            "postgresql://fake_user@db.example.invalid/fake_db",
            "postgresql://fake_user:fake_password@/fake_db",
            "postgresql://fake_user:fake_password@db.example.invalid/",
            "postgresql://fake_user:fake_password@db.example.invalid:0/fake_db",
            "postgresql://fake_user:fake_password@db.example.invalid:65536/fake_db",
            "postgresql://fake_user:fake_password@db.example.invalid:invalid/fake_db",
            FAKE_URI + "#fragment",
            FAKE_URI + " ",
            FAKE_URI.replace("fake_password", "%ZZ"),
        )
        for uri in invalid:
            with self.subTest(uri=uri):
                with self.assertRaises(ConfigurationError):
                    self.settings(DATABASE_URL=uri)

    def test_defaults_and_repr_do_not_include_connection_secrets(self):
        settings = self.settings()
        self.assertEqual(settings.port, 5432)
        self.assertEqual(settings.pool_max_size, 5)
        for secret in ("fake_user", "fake_password", "db.example.invalid", "fake_db"):
            self.assertNotIn(secret, repr(settings))

    def test_uri_decoding_preserves_encoded_reserved_characters(self):
        settings = self.settings(
            DATABASE_URL="postgres://fake%40user:pass%40word%3A%23%25@db.example.invalid/fake%2Ddb"
        )
        self.assertEqual(settings.user, "fake@user")
        self.assertEqual(settings.password, "pass@word:#%")
        self.assertEqual(settings.database, "fake-db")
        self.assertEqual(settings.port, 5432)

    def test_rejects_tls_downgrade_and_arbitrary_startup_parameters(self):
        for suffix in (
            "sslmode=disable", "sslmode=prefer", "sslmode=require",
            "sslmode=verify-ca", "options=secret", "sslmode=verify-full&sslmode=disable",
            "pgbouncer=maybe", "broken", "application_name=secret",
        ):
            with self.subTest(suffix=suffix):
                with self.assertRaises(ConfigurationError):
                    self.settings(DATABASE_URL=FAKE_URI + "?" + suffix)

    def test_accepts_verified_tls_and_pooler_hint(self):
        settings = self.settings(DATABASE_URL=FAKE_URI + "?sslmode=verify-full&pgbouncer=true")
        self.assertEqual(settings.host, "db.example.invalid")

    def test_numeric_settings_reject_invalid_or_unbounded_values(self):
        for name, values in (
            ("DATABASE_POOL_MAX_SIZE", ("0", "21", "-1", "1.5", "fake_password")),
            ("DATABASE_CONNECT_TIMEOUT_SECONDS", ("0", "-1", "nan", "inf", "fake_password")),
            ("DATABASE_COMMAND_TIMEOUT_SECONDS", ("0", "-1", "nan", "-inf", "fake_password")),
        ):
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ConfigurationError) as caught:
                        self.settings(**{name: value})
                    self.assertNotIn("fake_password", str(caught.exception))

    def test_environment_overrides_file_without_global_mutation_or_interpolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text(
                'DATABASE_URL="postgresql://fake:${UNSET_FAKE_PASSWORD}@db.example.invalid/fake_db"\n'
                "DATABASE_POOL_MAX_SIZE=2\nDATABASE_SSL_ROOT_CERT=certs/root.pem\n",
                encoding="utf-8",
            )
            settings = load_database_settings(path, {"DATABASE_POOL_MAX_SIZE": "3"})
            self.assertEqual(settings.password, "${UNSET_FAKE_PASSWORD}")
            self.assertEqual(settings.pool_max_size, 3)
            self.assertEqual(settings.ssl_root_cert, Path(folder) / "certs" / "root.pem")
            overridden = load_database_settings(path, {"DATABASE_URL": FAKE_URI})
            self.assertEqual(overridden.password, "fake_password")

    def test_root_cert_env_overrides_uri_and_system_uses_default_trust(self):
        settings = self.settings(
            DATABASE_URL=FAKE_URI + "?sslrootcert=uri.pem", DATABASE_SSL_ROOT_CERT="env.pem"
        )
        self.assertEqual(settings.ssl_root_cert, Path.cwd() / "env.pem")
        self.assertIsNone(self.settings(DATABASE_SSL_ROOT_CERT="system").ssl_root_cert)

    def test_invalid_env_file_is_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_bytes(b"\xfffake_password")
            with self.assertRaises(ConfigurationError) as caught:
                load_database_settings(path, {})
            rendered = "".join(traceback.format_exception(caught.exception))
            self.assertNotIn("fake_password", rendered)


class LoggingConfigurationTests(unittest.TestCase):
    def test_defaults_without_database_credentials(self):
        self.assertEqual(load_log_level(None, {}), logging.INFO)

    def test_accepts_known_levels_case_insensitively(self):
        for name, expected in (("debug", logging.DEBUG), (" INFO ", logging.INFO),
                               ("WARNING", logging.WARNING), ("ERROR", logging.ERROR),
                               ("CRITICAL", logging.CRITICAL)):
            with self.subTest(name=name):
                self.assertEqual(load_log_level(None, {"LOG_LEVEL": name}), expected)

    def test_unknown_level_does_not_leak_invalid_value(self):
        with self.assertRaises(ConfigurationError) as caught:
            load_log_level(None, {"LOG_LEVEL": "fake_password"})
        self.assertNotIn("fake_password", str(caught.exception))

    def test_process_log_level_overrides_local_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("LOG_LEVEL=ERROR\n", encoding="utf-8")
            self.assertEqual(load_log_level(path, {}), logging.ERROR)
            self.assertEqual(load_log_level(path, {"LOG_LEVEL": "WARNING"}), logging.WARNING)
