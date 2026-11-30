"""JWT policy must be operator-configured and independent of user tokens."""

import dataclasses
import tempfile
import unittest
from pathlib import Path

from app.core.config import ConfigurationError, JwtSettings, load_jwt_settings

ENV = {
    "SUPABASE_URL": "https://auth.example.invalid",
    "SUPABASE_JWT_AUDIENCE": "authenticated",
    "SUPABASE_JWT_ALGORITHMS": "ES256",
}


class JwtConfigurationTests(unittest.TestCase):
    def test_derives_only_project_urls_not_audience_or_algorithm(self):
        settings = load_jwt_settings(None, ENV)
        self.assertEqual(settings.issuer, ENV["SUPABASE_URL"] + "/auth/v1")
        self.assertEqual(settings.jwks_url, settings.issuer + "/.well-known/jwks.json")
        self.assertEqual(settings.algorithms, ("ES256",))
        self.assertNotIn("example.invalid", repr(settings))

    def test_required_policy_is_not_guessed(self):
        for name in ENV:
            with self.subTest(name=name):
                values = ENV.copy()
                values.pop(name)
                with self.assertRaises(ConfigurationError):
                    load_jwt_settings(None, values)

    def test_refuses_unsigned_symmetric_unknown_duplicate_algorithms(self):
        for value in ("none", "HS256", "ES512", "ES256,HS256", "ES256,ES256", "ES256,"):
            with self.subTest(value=value):
                with self.assertRaises(ConfigurationError):
                    load_jwt_settings(None, {**ENV, "SUPABASE_JWT_ALGORITHMS": value})

    def test_can_explicitly_enable_both_asymmetric_algorithms(self):
        settings = load_jwt_settings(None, {**ENV, "SUPABASE_JWT_ALGORITHMS": "ES256, RS256"})
        self.assertEqual(settings.algorithms, ("ES256", "RS256"))

    def test_rejects_other_jwks_origin_path_redirect_parameters_and_plaintext(self):
        for url in (
            "http://auth.example.invalid/auth/v1/.well-known/jwks.json",
            "https://other.example.invalid/auth/v1/.well-known/jwks.json",
            "https://auth.example.invalid/other",
            "https://fake_secret@auth.example.invalid/auth/v1/.well-known/jwks.json",
            "https://auth.example.invalid/auth/v1/.well-known/jwks.json?fake_secret=1",
            "https://auth.example.invalid:444/auth/v1/.well-known/jwks.json",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ConfigurationError) as caught:
                    load_jwt_settings(None, {**ENV, "SUPABASE_JWKS_URL": url})
                self.assertNotIn("fake_secret", str(caught.exception))

    def test_rejects_invalid_project_url_and_issuer(self):
        for name in ("SUPABASE_URL", "SUPABASE_JWT_ISSUER"):
            for value in ("http://example.invalid", "https://fake_secret@example.invalid",
                          "https://example.invalid?fake_secret=x", "https://example.invalid/\n"):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ConfigurationError) as caught:
                        load_jwt_settings(None, {**ENV, name: value})
                    self.assertNotIn("fake_secret", str(caught.exception))

    def test_cache_and_timeout_bounds_apply_to_direct_construction(self):
        base = load_jwt_settings(None, ENV)
        for field, value in (("cache_ttl", 0), ("cache_ttl", 601),
                             ("request_timeout", float("inf")), ("request_timeout", 31),
                             ("refresh_cooldown", -1), ("refresh_cooldown", 301)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ConfigurationError):
                    dataclasses.replace(base, **{field: value})

    def test_process_environment_overrides_file_without_token_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("\n".join(f"{key}={value}" for key, value in ENV.items()), encoding="utf-8")
            settings = load_jwt_settings(path, {"SUPABASE_JWT_AUDIENCE": "test-audience"})
            self.assertEqual(settings.audience, "test-audience")
