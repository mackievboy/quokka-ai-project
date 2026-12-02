"""Independent fake cursor keys; no secret generation or external configuration."""

import base64
import dataclasses
import tempfile
import traceback
import unittest
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import ConfigurationError, CursorSettings, load_cursor_settings
from app.core.cursor import CursorScope, InvalidCursor, conditions_digest

KEY = b"synthetic-key-" * 2 + b"1234"
ENCODED = base64.b64encode(KEY).decode("ascii")
VALUES = {"PUBLIC_READ_CURSOR_KEY_BASE64": ENCODED, "PUBLIC_READ_CURSOR_ENVIRONMENT": "test",
          "PUBLIC_READ_CURSOR_KEY_VERSION": "cursor-v1"}


class CursorConfigurationTests(unittest.TestCase):
    def test_requires_all_three_values_and_never_falls_back_to_jwt(self):
        for missing in VALUES:
            values = {k: v for k, v in VALUES.items() if k != missing}
            values["SUPABASE_JWT_SECRET"] = ENCODED
            with self.subTest(missing=missing), self.assertRaises(ConfigurationError):
                load_cursor_settings(None, values)

    def test_decoded_32_byte_boundary_and_no_encoding_length_confusion(self):
        for length in (0, 1, 24, 31):
            with self.subTest(length=length), self.assertRaises(ConfigurationError):
                load_cursor_settings(None, {**VALUES,
                    "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(b"x" * length).decode()})
        for length in (32, 64):
            key = b"x" * length
            settings = load_cursor_settings(None, {**VALUES,
                "PUBLIC_READ_CURSOR_KEY_BASE64": base64.b64encode(key).decode()})
            self.assertEqual(settings.secret, key)

    def test_invalid_base64_padding_whitespace_unicode_and_size_are_sanitized(self):
        for value in ("synthetic-invalid-secret!", ENCODED + "=", ENCODED.rstrip("="),
                      " " + ENCODED, ENCODED + "\n", "한글비밀", "x" * 4097):
            with self.subTest(length=len(value)):
                with self.assertRaises(ConfigurationError) as caught:
                    load_cursor_settings(None, {**VALUES, "PUBLIC_READ_CURSOR_KEY_BASE64": value})
                rendered = "".join(traceback.format_exception(caught.exception))
                self.assertNotIn(value, rendered)
                self.assertNotIn(ENCODED, rendered)

    def test_labels_are_explicit_bounded_ascii_and_not_trimmed_silently(self):
        for name in ("PUBLIC_READ_CURSOR_ENVIRONMENT", "PUBLIC_READ_CURSOR_KEY_VERSION"):
            for value in ("", " ", "test ", "a\nb", "한글", "x" * 65, "../private"):
                with self.subTest(name=name, value=value), self.assertRaises(ConfigurationError):
                    load_cursor_settings(None, {**VALUES, name: value})

    def test_secret_repr_exclusion_and_immutable_settings(self):
        settings = load_cursor_settings(None, VALUES)
        self.assertNotIn(KEY.decode(), repr(settings))
        self.assertNotIn(ENCODED, repr(settings))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            settings.key_version = "other"

    def test_environment_overrides_file_without_mutating_or_interpolating_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.env"
            path.write_text("\n".join(f"{k}={v}" for k, v in VALUES.items()), encoding="utf-8")
            settings = load_cursor_settings(path, {"PUBLIC_READ_CURSOR_ENVIRONMENT": "override"})
            self.assertEqual(settings.environment, "override")
            self.assertIn("PUBLIC_READ_CURSOR_ENVIRONMENT=test", path.read_text(encoding="utf-8"))
            path.write_text("PUBLIC_READ_CURSOR_KEY_BASE64=${SYNTHETIC_KEY}", encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                load_cursor_settings(path, {})

    def test_same_environment_instances_share_cursor_and_scope_changes_reject(self):
        now = datetime(2026, 12, 2, tzinfo=timezone.utc)
        first = load_cursor_settings(None, VALUES).codec(lambda: now)
        second = load_cursor_settings(None, dict(VALUES)).codec(lambda: now)
        scope = CursorScope("/stores", "synthetic-catalog", conditions_digest({"limit": 1}))
        token = first.encode(scope, ("synthetic-position",))
        self.assertEqual(second.decode(token, scope).position, ("synthetic-position",))
        for change in ({"environment": "other"}, {"key_version": "cursor-v2"}, {"secret": b"other-key" * 8}):
            codec = dataclasses.replace(second, **change)
            with self.subTest(field=next(iter(change))), self.assertRaises(InvalidCursor):
                codec.decode(token, scope)

    def test_direct_construction_cannot_bypass_minimum_key_or_labels(self):
        for key, environment, version in ((b"short", "test", "v1"), (KEY, "", "v1"), (KEY, "test", "")):
            with self.assertRaises(ConfigurationError):
                CursorSettings(key, environment, version)
