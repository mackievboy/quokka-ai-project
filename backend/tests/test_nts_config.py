"""NTS configuration with synthetic secrets only; no real .env reads."""

from pathlib import Path
import tempfile
import unittest

from app.core.config import ConfigurationError, NtsSettings, load_nts_settings


class NtsConfigurationTests(unittest.TestCase):
    def test_process_only_and_repr_hide_key(self):
        settings = load_nts_settings(None, {"NTS_API_KEY": "synthetic-nts-secret"})
        self.assertEqual(settings.api_key, "synthetic-nts-secret")
        self.assertNotIn("synthetic-nts-secret", repr(settings))
        self.assertEqual(settings.request_timeout, 5)

    def test_process_precedence_and_no_interpolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.env"
            path.write_text("NTS_OTHER_KEY=changed\nNTS_API_KEY='synthetic${NTS_OTHER_KEY}'\n", encoding="utf-8")
            self.assertEqual(load_nts_settings(path, {}).api_key, "synthetic${NTS_OTHER_KEY}")
            self.assertEqual(load_nts_settings(path, {"NTS_API_KEY": "process-key"}).api_key, "process-key")

    def test_missing_blank_control_non_ascii_and_overlong_keys_are_safe_errors(self):
        for key in (None, "", " ", "secret\nvalue", " secret", "secret\tvalue", "비밀", "x" * 4097):
            with self.subTest(kind=type(key).__name__), self.assertRaises(ConfigurationError) as caught:
                load_nts_settings(None, {} if key is None else {"NTS_API_KEY": key})
            self.assertNotIn("secret", str(caught.exception))

    def test_invalid_timeout_is_rejected(self):
        for timeout in (True, 0, -1, 31, float("inf"), float("nan"), "5"):
            with self.subTest(timeout=timeout), self.assertRaises(ConfigurationError):
                NtsSettings("synthetic-key", timeout)
