"""Issuer configuration tests; fake settings only, no env/CA reads on import."""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from app.core import r2_issuer
from app.core.config import ConfigurationError
from app.core.r2_issuer import ISSUER_PATH, R2IssuerSettings, load_r2_issuer_settings

TOKEN = "SYNTHETIC_ISSUER_SERVICE_TOKEN"
ENDPOINT = "https://issuer.example.invalid:8443" + ISSUER_PATH
CA = Path(tempfile.gettempdir()).resolve() / "synthetic-issuer-ca.crt"


class R2IssuerConfigurationTests(unittest.TestCase):
    def settings(self):
        return R2IssuerSettings(ENDPOINT, CA, TOKEN)

    def test_loads_only_explicit_values_and_hides_repr(self):
        settings = load_r2_issuer_settings(None, {
            "R2_ISSUER_URL": ENDPOINT, "R2_ISSUER_CA_CERT": str(CA), "R2_ISSUER_SERVICE_BEARER": TOKEN})
        self.assertEqual(settings, self.settings())
        self.assertEqual(settings.request_timeout, 2)
        for secret in (TOKEN, str(CA), "issuer.example.invalid"):
            self.assertNotIn(secret, repr(settings))

    def test_environment_over_file_precedence_without_secret_interpolation(self):
        with tempfile.TemporaryDirectory(prefix="quokka-r2-config-") as directory:
            path = Path(directory) / "fake.env"
            path.write_text("R2_ISSUER_URL=" + ENDPOINT + "\nR2_ISSUER_CA_CERT=" + CA.as_posix()
                            + "\nR2_ISSUER_SERVICE_BEARER=${NOT_EXPANDED}\n", encoding="utf-8")
            self.assertEqual(load_r2_issuer_settings(path, {}).service_bearer, "${NOT_EXPANDED}")
            self.assertEqual(load_r2_issuer_settings(path, {"R2_ISSUER_SERVICE_BEARER": TOKEN}).service_bearer, TOKEN)

    def test_missing_environment_and_unsafe_endpoints_fail_without_echo(self):
        with self.assertRaises(ConfigurationError):
            load_r2_issuer_settings(None, {})
        for endpoint in (None, "", ENDPOINT.replace("https:", "http:"), ENDPOINT + "?", ENDPOINT + "#",
                         ENDPOINT.replace("https://", "https://" + TOKEN + "@"),
                         ENDPOINT + "/", ENDPOINT.replace(":8443", ":99999"), ENDPOINT + "\n"):
            with self.assertRaises(ConfigurationError) as caught:
                replace(self.settings(), endpoint=endpoint)
            self.assertNotIn(TOKEN, str(caught.exception))

    def test_invalid_ca_and_bearer_are_rejected_without_reading_file(self):
        for value in (None, "ca.crt", Path("relative.crt")):
            with self.assertRaises(ConfigurationError):
                replace(self.settings(), ca_cert=value)
        for value in (None, "", "Bearer " + TOKEN, TOKEN + "\n", "x" * 4097, "\ud800"):
            with self.assertRaises(ConfigurationError):
                replace(self.settings(), service_bearer=value)

    def test_resource_budgets_are_bounded_and_reject_bool_nonfinite(self):
        for field, values in (("request_timeout", (None, True, 0, -1, 2.01, float("nan"), float("inf"), 10**400)),
                              ("max_response_bytes", (None, True, 0, 65537)),
                              ("max_connections", (None, True, 0, 21))):
            for value in values:
                with self.assertRaises(ConfigurationError):
                    replace(self.settings(), **{field: value})

    def test_import_performs_no_environment_ca_or_client_reads(self):
        class EnvironmentGuard(Mapping):
            def __getitem__(self, key):
                raise AssertionError("Environment read during import.")
            def __iter__(self):
                raise AssertionError("Environment iteration during import.")
            def __len__(self):
                raise AssertionError("Environment inspection during import.")
        with (patch("os.environ", EnvironmentGuard()), patch("os.getenv") as getenv,
              patch("ssl.create_default_context") as tls, patch("httpx.AsyncClient") as client):
            runpy.run_path(r2_issuer.__file__)
            from app.services import r2_issuer as service
            runpy.run_path(service.__file__)
        getenv.assert_not_called()
        tls.assert_not_called()
        client.assert_not_called()
