"""Verify asymmetric Supabase access tokens without granting store/admin permissions."""

import math
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

import httpx
import jwt

from ..core.config import JwtSettings
from .errors import InvalidAccessToken
from .jwks import JwksCache

MAX_TOKEN_BYTES = 16384
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", re.ASCII)


@dataclass(frozen=True, repr=False)
class AuthenticatedUser:
    user_id: UUID
    expires_at: float


class JwtVerifier:
    def __init__(self, settings: JwtSettings, client: httpx.AsyncClient,
                 clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.keys = JwksCache(settings, client, clock)

    async def verify(self, token: str) -> AuthenticatedUser:
        if (not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES
                or TOKEN_PATTERN.fullmatch(token) is None):
            raise InvalidAccessToken()
        try:
            header = jwt.get_unverified_header(token)
            algorithm, kid = header.get("alg"), header.get("kid")
            if (algorithm not in self.settings.algorithms or not isinstance(kid, str)
                    or not 0 < len(kid) <= 256
                    or set(header) & {"jku", "jwk", "x5u", "crit"}):
                raise InvalidAccessToken()
        except Exception:
            raise InvalidAccessToken() from None
        # Only kid/alg select a key. Unverified payloads never select URLs or identity.
        key = await self.keys.get_key(kid, algorithm)
        try:
            claims = jwt.decode(
                token, key.key, algorithms=list(self.settings.algorithms),
                issuer=self.settings.issuer, audience=self.settings.audience,
                options={"require": ["iss", "aud", "sub", "exp", "iat"]},
            )
            for name in ("iat", "exp", "nbf"):
                if name in claims:
                    value = claims[name]
                    if type(value) not in {int, float} or not math.isfinite(value):
                        raise InvalidAccessToken()
            if claims["exp"] <= claims["iat"]:
                raise InvalidAccessToken()
            user_id = UUID(claims["sub"])
        except Exception:
            raise InvalidAccessToken() from None
        return AuthenticatedUser(user_id=user_id, expires_at=float(claims["exp"]))


@asynccontextmanager
async def jwt_verifier(settings: JwtSettings) -> AsyncIterator[JwtVerifier]:
    """Own one HTTP client/cache per lifecycle; no network request until verification."""
    async with httpx.AsyncClient(
        timeout=settings.request_timeout, verify=True,
        follow_redirects=False, trust_env=False,
        headers={"Accept": "application/json"},
    ) as client:
        yield JwtVerifier(settings, client)
