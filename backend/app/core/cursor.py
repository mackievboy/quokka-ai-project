"""Backend-internal signed cursors. No HTTP contract or environment loading."""

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

MAX_CURSOR_LENGTH = 2048
LIFETIME_SECONDS = 600


class InvalidCursor(ValueError):
    def __init__(self):
        super().__init__("Invalid or expired cursor.")


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def conditions_digest(conditions: Mapping) -> str:
    return hashlib.sha256(_json(dict(conditions))).hexdigest()


def _label(value: str) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 128


@dataclass(frozen=True)
class CursorScope:
    endpoint: str
    catalog_version: str
    conditions_digest: str
    store_id: str | None = None
    period: tuple[str, str] | None = None

    def __post_init__(self):
        if (not _label(self.endpoint) or not _label(self.catalog_version)
                or not isinstance(self.conditions_digest, str)
                or re.fullmatch(r"[0-9a-f]{64}", self.conditions_digest) is None
                or (self.store_id is not None and not _label(self.store_id))
                or (self.period is not None and (not isinstance(self.period, tuple)
                    or len(self.period) != 2 or not all(_label(v) for v in self.period)))):
            raise ValueError("Invalid cursor scope.")

    def payload(self) -> dict:
        return {"endpoint": self.endpoint, "catalog": self.catalog_version,
                "conditions": self.conditions_digest, "store": self.store_id,
                "period": list(self.period) if self.period is not None else None}


@dataclass(frozen=True)
class CursorState:
    position: tuple[str | int, ...]
    issued_at: int
    expires_at: int


def _position(value: object) -> bool:
    return (isinstance(value, (list, tuple)) and 1 <= len(value) <= 4
            and all((type(v) is int and abs(v) <= 10**16)
                    or (isinstance(v, str) and 1 <= len(v) <= 128) for v in value))


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidCursor()
        result[key] = value
    return result


@dataclass(frozen=True, repr=False)
class CursorCodec:
    secret: bytes = field(repr=False)
    environment: str
    key_version: str
    clock: Callable[[], datetime] = field(repr=False)

    def __post_init__(self):
        if (not isinstance(self.secret, bytes) or len(self.secret) < 32
                or not _label(self.environment) or not _label(self.key_version)):
            raise ValueError("Cursor requires a separate key of at least 32 bytes and explicit scope.")

    def _now(self) -> int:
        now = self.clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValueError("Cursor clock must return an aware datetime.")
        return int(now.timestamp())

    def encode(self, scope: CursorScope, position: tuple, *,
               continuation: CursorState | None = None) -> str:
        now = self._now()
        issued = now if continuation is None else continuation.issued_at
        expires = issued + LIFETIME_SECONDS
        if (not _position(position) or type(issued) is not int
                or issued > now or now >= expires
                or (continuation is not None and continuation.expires_at != expires)):
            raise InvalidCursor()
        payload = {"v": 1, "env": self.environment, "kid": self.key_version,
                   "scope": scope.payload(), "position": list(position),
                   "iat": issued, "exp": expires}
        body = base64.urlsafe_b64encode(_json(payload)).rstrip(b"=")
        signature = hmac.digest(self.secret, body, "sha256")
        token = (body + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode("ascii")
        if len(token) > MAX_CURSOR_LENGTH:
            raise InvalidCursor()
        return token

    def decode(self, token: str, scope: CursorScope) -> CursorState:
        try:
            if (not isinstance(token, str) or not 1 <= len(token) <= MAX_CURSOR_LENGTH
                    or re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{43}", token) is None):
                raise InvalidCursor()
            body, signature = token.encode("ascii").split(b".")
            expected = base64.urlsafe_b64encode(hmac.digest(self.secret, body, "sha256")).rstrip(b"=")
            if not hmac.compare_digest(expected, signature):
                raise InvalidCursor()
            raw = base64.b64decode(body + b"=" * (-len(body) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw, object_pairs_hook=_no_duplicates)
            if (not isinstance(payload, dict)
                    or set(payload) != {"v", "env", "kid", "scope", "position", "iat", "exp"}
                    or type(payload["v"]) is not int or payload["v"] != 1
                    or payload["env"] != self.environment or payload["kid"] != self.key_version
                    or _json(payload["scope"]) != _json(scope.payload())
                    or not _position(payload["position"])
                    or type(payload["iat"]) is not int or type(payload["exp"]) is not int
                    or payload["exp"] != payload["iat"] + LIFETIME_SECONDS
                    or not payload["iat"] <= self._now() < payload["exp"]):
                raise InvalidCursor()
            return CursorState(tuple(payload["position"]), payload["iat"], payload["exp"])
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            raise InvalidCursor() from None
