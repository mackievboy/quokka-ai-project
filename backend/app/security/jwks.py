"""Bounded asynchronous JWKS retrieval for one configured Supabase project."""

import asyncio
import json
import time
from collections.abc import Callable

import httpx
import jwt

from ..core.config import JwtSettings
from .errors import AuthenticationUnavailable, InvalidAccessToken

MAX_JWKS_BYTES = 65536
MAX_JWKS_KEYS = 64


class JwksCache:
    def __init__(self, settings: JwtSettings, client: httpx.AsyncClient,
                 clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.client = client
        self.clock = clock
        self._keys: dict[tuple[str, str], jwt.PyJWK] = {}
        self._expires = 0.0
        self._retry_after = 0.0
        self._refresh_failed = False
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str, algorithm: str) -> jwt.PyJWK:
        # Expired keys are never used after a refresh failure.
        key = self._keys.get((kid, algorithm))
        if key is not None and self.clock() < self._expires:
            return key
        async with self._lock:
            now = self.clock()
            key = self._keys.get((kid, algorithm))
            if key is not None and now < self._expires:
                return key
            if now < self._retry_after:
                if self._refresh_failed:
                    raise AuthenticationUnavailable()
                if self._keys and now < self._expires:
                    raise InvalidAccessToken()
                raise AuthenticationUnavailable()
            # Throttle unknown kids and failed requests without caching attacker input.
            self._retry_after = now + self.settings.refresh_cooldown
            try:
                async with asyncio.timeout(self.settings.request_timeout):
                    keys = await self._fetch()
            except asyncio.CancelledError:
                # An interrupted fetch cannot establish that an unknown kid is invalid.
                # Keep the cooldown and valid cached keys, but report lookup unavailability.
                self._refresh_failed = True
                raise
            except Exception:
                self._refresh_failed = True
                raise AuthenticationUnavailable() from None
            self._refresh_failed = False
            self._keys = keys
            self._expires = self.clock() + self.settings.cache_ttl
            key = keys.get((kid, algorithm))
            if key is None:
                raise InvalidAccessToken()
            return key

    async def _fetch(self) -> dict[tuple[str, str], jwt.PyJWK]:
        body = bytearray()
        async with self.client.stream(
            "GET", self.settings.jwks_url,
            timeout=self.settings.request_timeout, follow_redirects=False,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        ) as response:
            if (response.status_code != 200
                    or response.headers.get("content-encoding", "identity").lower() != "identity"):
                raise AuthenticationUnavailable()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_JWKS_BYTES:
                    raise AuthenticationUnavailable()
                body.extend(chunk)
        payload = json.loads(body)
        items = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(items, list) or not 0 < len(items) <= MAX_JWKS_KEYS:
            raise AuthenticationUnavailable()
        keys = {}
        for item in items:
            if not isinstance(item, dict) or set(item) & {"d", "p", "q", "dp", "dq", "qi", "oth", "k"}:
                raise AuthenticationUnavailable()
            if item.get("use", "sig") != "sig":
                continue
            if "key_ops" in item and (not isinstance(item["key_ops"], list) or "verify" not in item["key_ops"]):
                continue
            kid = item.get("kid")
            if not isinstance(kid, str) or not 0 < len(kid) <= 256:
                continue
            if item.get("kty") == "EC" and item.get("crv") == "P-256":
                algorithm = "ES256"
            elif item.get("kty") == "RSA":
                algorithm = "RS256"
            else:
                continue
            if algorithm not in self.settings.algorithms or item.get("alg", algorithm) != algorithm:
                continue
            key = jwt.PyJWK.from_dict(item, algorithm=algorithm)
            if algorithm == "RS256" and key.key.key_size < 2048:
                raise AuthenticationUnavailable()
            if (kid, algorithm) in keys:
                raise AuthenticationUnavailable()
            keys[kid, algorithm] = key
        if not keys:
            raise AuthenticationUnavailable()
        return keys
