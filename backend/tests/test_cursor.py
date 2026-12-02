"""Signed cursor boundaries with a fake clock and separate fake keys."""

import base64
import dataclasses
import hmac
import json
import unittest
from datetime import datetime, timedelta, timezone

from app.core.cursor import (CursorCodec, CursorScope, InvalidCursor,
                             conditions_digest)

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


class CursorTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.codec = CursorCodec(b"fake-cursor-key-" * 3, "test", "key-1", lambda: self.now)
        self.scope = CursorScope("/stores", "catalog-1", conditions_digest({"q": "example", "limit": 20}))

    def signed(self, payload):
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=")
        signature = base64.urlsafe_b64encode(hmac.digest(self.codec.secret, body, "sha256")).rstrip(b"=")
        return (body + b"." + signature).decode()

    def payload(self):
        token = self.codec.encode(self.scope, (0, 120, "store"))
        body = token.split(".")[0]
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))

    def test_round_trip_and_no_raw_search_or_coordinates(self):
        token = self.codec.encode(self.scope, (0, 120, "store"))
        self.assertLessEqual(len(token), 2048)
        state = self.codec.decode(token, self.scope)
        self.assertEqual(state.position, (0, 120, "store"))
        raw = base64.urlsafe_b64decode(token.split(".")[0] + "==").decode()
        self.assertNotIn("example", raw)
        self.assertNotIn(self.codec.secret.decode(), repr(self.codec))

    def test_expiry_boundary_and_continuation_do_not_extend_lifetime(self):
        token = self.codec.encode(self.scope, ("first",))
        self.now += timedelta(seconds=599)
        state = self.codec.decode(token, self.scope)
        second = self.codec.encode(self.scope, ("second",), continuation=state)
        self.assertEqual(self.codec.decode(second, self.scope).expires_at, int(NOW.timestamp()) + 600)
        self.now += timedelta(seconds=1)
        for value in (token, second):
            with self.assertRaises(InvalidCursor):
                self.codec.decode(value, self.scope)
        with self.assertRaises(InvalidCursor):
            self.codec.encode(self.scope, ("third",), continuation=state)

    def test_tampered_truncated_and_oversize_are_safe_errors(self):
        token = self.codec.encode(self.scope, ("position",))
        for value in ("", "x" * 2049, token[:-1], "!" + token[1:],
                      ("A" if token[0] != "A" else "B") + token[1:], None, "a.b"):
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaises(InvalidCursor) as caught:
                    self.codec.decode(value, self.scope)
                self.assertEqual(str(caught.exception), "Invalid or expired cursor.")

    def test_scope_and_key_changes_invalidate(self):
        token = self.codec.encode(self.scope, ("position",))
        for scope in (dataclasses.replace(self.scope, endpoint="/menus"),
                      dataclasses.replace(self.scope, store_id="other"),
                      dataclasses.replace(self.scope, period=("from", "to")),
                      dataclasses.replace(self.scope, catalog_version="catalog-2"),
                      dataclasses.replace(self.scope, conditions_digest=conditions_digest({"limit": 21}))):
            with self.assertRaises(InvalidCursor):
                self.codec.decode(token, scope)
        for codec in (dataclasses.replace(self.codec, secret=b"other-fake-key" * 3),
                      dataclasses.replace(self.codec, key_version="key-2"),
                      dataclasses.replace(self.codec, environment="other")):
            with self.assertRaises(InvalidCursor):
                codec.decode(token, self.scope)

    def test_signed_payload_still_checks_shape_types_and_times(self):
        original = self.payload()
        for key, value in (("v", True), ("v", 2), ("iat", True), ("exp", "later"),
                           ("position", [False]), ("position", []), ("position", [None]),
                           ("position", [10**17]), ("scope", None), ("exp", original["exp"] + 1),
                           ("iat", original["iat"] + 1)):
            payload = {**original, key: value}
            with self.subTest(key=key, value=value), self.assertRaises(InvalidCursor):
                self.codec.decode(self.signed(payload), self.scope)
        for payload in ({**original, "extra": 1}, {k: v for k, v in original.items() if k != "position"}):
            with self.assertRaises(InvalidCursor):
                self.codec.decode(self.signed(payload), self.scope)

    def test_duplicate_json_keys_rejected_after_valid_signature(self):
        raw = json.dumps(self.payload())[:-1] + ', "v": 1}'
        body = base64.urlsafe_b64encode(raw.encode()).rstrip(b"=")
        sig = base64.urlsafe_b64encode(hmac.digest(self.codec.secret, body, "sha256")).rstrip(b"=")
        with self.assertRaises(InvalidCursor):
            self.codec.decode((body + b"." + sig).decode(), self.scope)

    def test_key_and_clock_validation(self):
        with self.assertRaises(ValueError):
            dataclasses.replace(self.codec, secret=b"short")
        with self.assertRaises(ValueError):
            dataclasses.replace(self.codec, clock=lambda: NOW.replace(tzinfo=None)).encode(self.scope, ("x",))
        token = self.codec.encode(self.scope, ("x",))
        self.now -= timedelta(seconds=1)
        with self.assertRaises(InvalidCursor):
            self.codec.decode(token, self.scope)

    def test_conditions_order_is_canonical(self):
        self.assertEqual(conditions_digest({"a": 1, "b": 2}), conditions_digest({"b": 2, "a": 1}))
