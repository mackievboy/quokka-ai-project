"""Opt-in issuer client; no R2 reads, publication decisions, cache or retries."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import math
import re
import ssl
from uuid import UUID

import httpx

from app.core.r2_issuer import R2IssuerSettings

READ_TTL_SECONDS = 120
REFRESH_BEFORE_SECONDS = 30
_EXPIRY = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\Z")
_CREDENTIAL_FIELDS = ("object_key", "access_key_id", "secret_access_key", "session_token", "expires_at")


class R2IssuerError(RuntimeError):
    """Safe internal category; upstream bodies/headers/credentials are never attached."""

    def __init__(self, kind: str, *, http_status: int | None = None):
        self.kind, self.http_status = kind, http_status
        super().__init__("R2 credential issuance could not be completed.")


@dataclass(frozen=True, repr=False)
class R2ReadCredentials:
    object_key: str
    access_key_id: str
    secret_access_key: str
    session_token: str
    expires_at: datetime


class _NoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


def _tls_context(settings):
    # Explicitly trust the mounted issuer CA. No environment CA/proxy fallback.
    return ssl.create_default_context(cafile=str(settings.ca_cert))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def _constant(value):
    raise ValueError()


def _opaque(value):
    return (isinstance(value, str) and 1 <= len(value) <= 16384
            and all(33 <= ord(c) <= 126 for c in value))


def _credentials(data, expected_key, now):
    value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)
    if type(value) is not dict or not set(_CREDENTIAL_FIELDS) <= value.keys():
        raise ValueError()
    if value["object_key"] != expected_key or not all(_opaque(value[k]) for k in _CREDENTIAL_FIELDS[1:4]):
        raise ValueError()
    expiry = value["expires_at"]
    if not isinstance(expiry, str) or not _EXPIRY.fullmatch(expiry):
        raise ValueError()
    expires_at = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(now):
        raise ValueError()
    # No implicit clock-skew allowance/expiry extension before Infra measurement.
    remaining = (expires_at - now).total_seconds()
    if not REFRESH_BEFORE_SECONDS < remaining <= READ_TTL_SECONDS:
        raise ValueError()
    return R2ReadCredentials(expected_key, *(value[k] for k in _CREDENTIAL_FIELDS[1:4]), expires_at)


class R2IssuerClient:
    def __init__(self, settings: R2IssuerSettings, *, transport=None, clock=None):
        self.settings, self._transport = settings, transport
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._client = None

    async def __aenter__(self):
        if self._client is not None:
            raise R2IssuerError("client_error")
        transport = self._transport
        try:
            context = await asyncio.to_thread(_tls_context, self.settings)
            if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
                raise ValueError()
            limits = httpx.Limits(max_connections=self.settings.max_connections,
                                 max_keepalive_connections=self.settings.max_connections)
            if transport is None:
                transport = httpx.AsyncHTTPTransport(verify=context, trust_env=False, retries=0, limits=limits)
            self._client = httpx.AsyncClient(verify=context, trust_env=False, follow_redirects=False,
                timeout=self.settings.request_timeout, limits=limits, transport=transport,
                cookies=CookieJar(policy=_NoCookies()), headers={"Accept": "application/json",
                                                             "Accept-Encoding": "identity"})
        except (Exception, asyncio.CancelledError) as startup_error:
            if transport is not None:
                try:
                    await transport.aclose()
                except (Exception, asyncio.CancelledError):
                    pass
            if isinstance(startup_error, asyncio.CancelledError):
                raise
            raise R2IssuerError("client_error") from None
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None):
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except (Exception, asyncio.CancelledError) as error:
                if exc_type is not None:
                    return False
                if isinstance(error, asyncio.CancelledError):
                    raise
                raise R2IssuerError("client_error") from None

    async def issue_read(self, store_id: str, asset_id: str, *, remaining_seconds: float | None = None) -> R2ReadCredentials:
        """Caller must check asset/store/public eligibility before requesting credentials.

        Pass the remaining cumulative issuer budget on subsequent coordinator calls.
        This method does not retry, cache credentials or prove object ownership.
        """
        if self._client is None:
            raise R2IssuerError("client_error")
        try:
            if any(not isinstance(v, str) or str(UUID(v)) != v for v in (store_id, asset_id)):
                raise ValueError()
            budget = self.settings.request_timeout
            if remaining_seconds is not None:
                if (type(remaining_seconds) not in (int, float) or not math.isfinite(remaining_seconds)
                        or remaining_seconds <= 0):
                    raise ValueError()
                budget = min(budget, remaining_seconds)
        except (ValueError, TypeError, OverflowError):
            raise R2IssuerError("invalid_request") from None
        expected_key = f"stores/{store_id}/thumbnails/{asset_id}.jpg"
        body = {"store_id": store_id, "asset_id": asset_id, "content_type": "image/jpeg", "purpose": "relay_read"}
        try:
            async with asyncio.timeout(budget):
                async with self._client.stream("POST", self.settings.endpoint, json=body, timeout=budget,
                    headers={"Authorization": "Bearer " + self.settings.service_bearer}) as response:
                    status = response.status_code
                    if status != 200:
                        kind = {400: "invalid_request", 401: "authentication_failed", 403: "scope_forbidden",
                                503: "unavailable"}.get(status, "unavailable" if 500 <= status < 600 else "http_error")
                        # Never parse or forward an issuer/proxy error body.
                        raise R2IssuerError(kind, http_status=status)
                    if (response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
                            or response.headers.get("content-encoding", "identity").strip().lower() != "identity"):
                        raise R2IssuerError("invalid_response", http_status=status)
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > self.settings.max_response_bytes:
                            raise R2IssuerError("invalid_response", http_status=status)
                        data.extend(chunk)
                try:
                    return _credentials(data, expected_key, self._clock())
                except (TypeError, ValueError, OverflowError, RecursionError):
                    raise R2IssuerError("invalid_response", http_status=status) from None
        except R2IssuerError:
            raise
        except asyncio.CancelledError:
            raise
        except (httpx.TimeoutException, TimeoutError):
            raise R2IssuerError("timeout") from None
        except (httpx.RequestError, OSError):
            raise R2IssuerError("connection_error") from None
        except Exception:
            raise R2IssuerError("client_error") from None
