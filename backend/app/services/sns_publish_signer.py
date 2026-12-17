"""Backend client adapter for PR #117 read-only R2 publish-JPEG presigned GET issuer.

Strictly matches infrastructure/cloudflare/r2_issuer/publish_jpeg.py (724d260):
- Endpoint: POST {origin}/internal/r2/publish-jpeg-get-url
- Auth: Authorization: Bearer <HS256 JWT>
    iss="quokka-backend-sns", aud="quokka-r2-publish-jpeg", 0 < exp - iat <= 60
    claims: approval_id, store_id, asset_id, sha256
- Body: {"approval_id", "store_id", "asset_id", "sha256"}
- Response (200): echoed identity fields + get_url (HTTPS presigned GET) + expires_at (UTC Z)

Separate from SNSPublishR2WriteIssuerClient (upload credentials). Never logs secrets or URLs.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.cookiejar import CookieJar
import hmac
import json
import math
from pathlib import Path
import re
import ssl
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import jwt

from app.core.config import ConfigurationError, _read_environment
from app.services.r2_issuer import _NoCookies
from app.services.r2_reader import _private_request, _protect_http_logs
from app.services.sns_publication import PublicationError, PublicationItem, aware, digest
from app.services.sns_publish_asset_store import _load_ssl_context, _validate_https_url

SIGN_PATH = "/internal/r2/publish-jpeg-get-url"
DEFAULT_BUCKET = "quokka-dev-sns-publish-jpegs"
ISSUER = "quokka-backend-sns"
AUDIENCE = "quokka-r2-publish-jpeg"
PROOF_TTL_SECONDS = 60
URL_TTL_SECONDS = 1800
URL_TTL_SLACK_SECONDS = 5
MAX_RESPONSE_BYTES = 16384
IDENTITY_FIELDS = ("approval_id", "store_id", "asset_id", "sha256")
_SECRET_RE = re.compile(r"^[A-Za-z0-9_+/=-]{32,128}\Z")
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\Z")
_EXPIRY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\Z")


def _parse_timeout(raw: str | None) -> float:
    text = (raw or "").strip()
    if not text:
        return 15.0
    try:
        val = float(text)
    except ValueError:
        raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_TIMEOUT_SECONDS must be between 1 and 30.") from None
    if not math.isfinite(val) or not (1.0 <= val <= 30.0):
        raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_TIMEOUT_SECONDS must be between 1 and 30.")
    return val


@dataclass(frozen=True)
class R2PublishJpegSignerSettings:
    """Validated settings for the PR #117 read-only publish-JPEG presigned GET issuer."""

    endpoint: str
    ca_cert: Path
    approval_secret: str = field(repr=False)
    bucket: str = DEFAULT_BUCKET
    request_timeout: float = 15.0

    def __post_init__(self) -> None:
        _validate_https_url(self.endpoint, "R2_PUBLISH_JPEG_ISSUER_URL", require_nonempty_path=True)
        parsed = urlsplit(self.endpoint)
        if parsed.path != SIGN_PATH:
            raise ConfigurationError(f"R2_PUBLISH_JPEG_ISSUER_URL path must be {SIGN_PATH}.")
        if not isinstance(self.ca_cert, Path) or not self.ca_cert.is_absolute():
            raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_CA_CERT must be an absolute path.")
        if type(self.approval_secret) is not str or _SECRET_RE.fullmatch(self.approval_secret) is None:
            raise ConfigurationError("R2_PUBLISH_JPEG_APPROVAL_SECRET must be 32..128 safe ASCII characters.")
        if type(self.bucket) is not str or _BUCKET_RE.fullmatch(self.bucket) is None:
            raise ConfigurationError("R2_PUBLISH_JPEG_BUCKET must be a valid bucket name.")
        if not math.isfinite(self.request_timeout) or not (1.0 <= self.request_timeout <= 30.0):
            raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_TIMEOUT_SECONDS must be between 1 and 30.")


def load_publish_jpeg_signer_settings(env_file=None, environ=None) -> R2PublishJpegSignerSettings:
    """Load PR #117 signer settings from environment (Fail-Closed)."""
    values = _read_environment(env_file, environ)
    url = (values.get("R2_PUBLISH_JPEG_ISSUER_URL") or "").strip()
    if not url:
        raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_URL is required.")
    ca_raw = (values.get("R2_PUBLISH_JPEG_ISSUER_CA_CERT") or "").strip()
    if not ca_raw:
        raise ConfigurationError("R2_PUBLISH_JPEG_ISSUER_CA_CERT is required.")
    secret = (values.get("R2_PUBLISH_JPEG_APPROVAL_SECRET") or "").strip()
    if not secret:
        raise ConfigurationError("R2_PUBLISH_JPEG_APPROVAL_SECRET is required.")
    bucket = (values.get("R2_PUBLISH_JPEG_BUCKET") or DEFAULT_BUCKET).strip()
    timeout = _parse_timeout(values.get("R2_PUBLISH_JPEG_ISSUER_TIMEOUT_SECONDS"))
    _load_ssl_context(ca_raw, "R2_PUBLISH_JPEG_ISSUER_CA_CERT")
    return R2PublishJpegSignerSettings(
        endpoint=url,
        ca_cert=Path(ca_raw),
        approval_secret=secret,
        bucket=bucket,
        request_timeout=timeout,
    )


def has_publish_jpeg_signer_env(environ) -> bool:
    return any(
        (environ.get(name) or "").strip()
        for name in (
            "R2_PUBLISH_JPEG_ISSUER_URL",
            "R2_PUBLISH_JPEG_ISSUER_CA_CERT",
            "R2_PUBLISH_JPEG_APPROVAL_SECRET",
        )
    )


def _validate_signed_url(url: object, *, bucket: str, store_id: str, asset_id: str, sha256: str) -> str:
    if (
        type(url) is not str
        or not url
        or any(ord(c) <= 32 or ord(c) >= 127 for c in url)
        or "#" in url
        or "\\" in url
    ):
        raise PublicationError("INPUT_CHANGED")
    parts = urlsplit(url)
    expected_path = f"/{bucket}/stores/{store_id}/publish-jpegs/{asset_id}/{sha256}.jpg"
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or not parts.query
        or parts.path != expected_path
    ):
        raise PublicationError("INPUT_CHANGED")
    return url


class R2PublishJpegSigner:
    """TLS-verified HS256-proof client matching OwnerInstagram.sign_jpeg(item)."""

    def __init__(
        self,
        settings: R2PublishJpegSignerSettings,
        *,
        transport=None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "R2PublishJpegSigner":
        if self._client is not None:
            raise PublicationError("PUBLICATION_UNAVAILABLE")
        context = await asyncio.to_thread(
            _load_ssl_context, str(self.settings.ca_cert), "R2_PUBLISH_JPEG_ISSUER_CA_CERT"
        )
        limits = httpx.Limits(max_connections=4, max_keepalive_connections=4)
        transport = self._transport or httpx.AsyncHTTPTransport(
            verify=context, trust_env=False, retries=0, limits=limits
        )
        self._client = httpx.AsyncClient(
            verify=context,
            trust_env=False,
            follow_redirects=False,
            timeout=self.settings.request_timeout,
            limits=limits,
            transport=transport,
            cookies=CookieJar(policy=_NoCookies()),
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        )
        _protect_http_logs()
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def _build_payload_and_proof(self, item: PublicationItem) -> tuple[dict[str, str], str]:
        if type(item) is not PublicationItem:
            raise PublicationError("INPUT_CHANGED")
        approval_id = str(item.approval_id)
        store_id = str(item.store_id)
        asset_id = str(item.asset_id)
        digest(item.asset_sha256)
        payload = {
            "approval_id": approval_id,
            "store_id": store_id,
            "asset_id": asset_id,
            "sha256": item.asset_sha256,
        }
        now_ts = int(self._clock().timestamp()) if self._clock is not None else int(time.time())
        claims = {
            **payload,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now_ts,
            "exp": now_ts + PROOF_TTL_SECONDS,
        }
        token = jwt.encode(claims, self.settings.approval_secret, algorithm="HS256")
        return payload, token

    async def __call__(self, item: PublicationItem) -> tuple[str, datetime, str]:
        if self._client is None:
            raise PublicationError("PUBLICATION_UNAVAILABLE")
        payload, proof_token = self._build_payload_and_proof(item)
        marker = _private_request.set(True)
        try:
            async with asyncio.timeout(self.settings.request_timeout):
                async with self._client.stream(
                    "POST",
                    self.settings.endpoint,
                    json=payload,
                    headers={
                        "Authorization": "Bearer " + proof_token,
                        "Content-Type": "application/json",
                    },
                    timeout=self.settings.request_timeout,
                ) as response:
                    if response.status_code == 409:
                        raise PublicationError("INPUT_CHANGED")
                    if response.status_code != 200:
                        raise PublicationError("PUBLICATION_UNAVAILABLE")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise PublicationError("PUBLICATION_UNAVAILABLE")
                        raw.extend(chunk)
        except asyncio.CancelledError:
            raise
        except PublicationError:
            raise
        except Exception:
            raise PublicationError("PUBLICATION_UNAVAILABLE") from None
        finally:
            _private_request.reset(marker)

        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            raise PublicationError("PUBLICATION_UNAVAILABLE") from None

        if type(data) is not dict:
            raise PublicationError("PUBLICATION_UNAVAILABLE")

        expected_keys = {*IDENTITY_FIELDS, "get_url", "expires_at"}
        if set(data.keys()) != expected_keys:
            raise PublicationError("INPUT_CHANGED")

        for field_name in IDENTITY_FIELDS:
            if type(data.get(field_name)) is not str or not hmac.compare_digest(
                data[field_name], payload[field_name]
            ):
                raise PublicationError("INPUT_CHANGED")

        expiry_raw = data.get("expires_at")
        if type(expiry_raw) is not str or _EXPIRY_RE.fullmatch(expiry_raw) is None:
            raise PublicationError("INPUT_CHANGED")
        expires_at = aware(datetime.fromisoformat(expiry_raw.replace("Z", "+00:00")))
        now = aware(self._clock())
        if expires_at <= now or (expires_at - now).total_seconds() > URL_TTL_SECONDS + URL_TTL_SLACK_SECONDS:
            raise PublicationError("INPUT_CHANGED")

        url = _validate_signed_url(
            data.get("get_url"),
            bucket=self.settings.bucket,
            store_id=payload["store_id"],
            asset_id=payload["asset_id"],
            sha256=payload["sha256"],
        )
        return url, expires_at, payload["sha256"]


@asynccontextmanager
async def open_publish_jpeg_signer(
    settings: R2PublishJpegSignerSettings,
    *,
    transport=None,
    clock: Callable[[], datetime] | None = None,
):
    async with R2PublishJpegSigner(settings, transport=transport, clock=clock) as signer:
        yield signer
