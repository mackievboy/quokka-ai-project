"""Independent Backend JPEG publish-asset storage, R2 conditional PUT/412 verification, and DTO layer.

Strictly scoped to the JPEG conversion/R2 asset boundary. Contains NO approval
issuance/revocation/expiration, prepare state machine, publication claim, or DB
role/RLS auditing logic; those remain behind the injected PublishAssetDBSession
interface owned by the approval/publication layer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar
import hashlib
import hmac
import json
import math
from pathlib import Path
import re
import ssl
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx

from app.core.config import ConfigurationError, _read_environment
from app.services.ad_execution import ExecutionError
from app.services.r2_issuer import _NoCookies
from app.services.r2_reader import _private_request, _protect_http_logs
from app.services.sns_http import service_token, sns_origin
from app.services.sns_publication import PublicationError, aware, digest, require
from app.services.sns_publish_jpeg import (
    ConvertedPublishJPEG,
    JPEG_EOI,
    JPEG_SOI,
    LLMPublishJPEGClient,
    MAX_PUBLISH_JPEG_BYTES,
    PublishJPEGError,
    PublishJPEGProcessor,
    SAFE_PATH_RE,
)
from app.services.storage import R2PrivateStore, WriteCredentials

_R2_HOST_RE = re.compile(r"^[0-9a-f]{32}\.r2\.cloudflarestorage\.com\Z")
_R2_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\Z")
_EXPIRY_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\Z")


def _utc_z(value: datetime) -> str:
    return aware(value).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Minimal Interfaces & DTOs for the Approval Layer
# ---------------------------------------------------------------------------


@runtime_checkable
class PublishAssetDBSession(Protocol):
    """Transaction provider injected by the approval/publication DB layer.

    Implementations bind actor/store RLS context and enforce role/read-only
    auditing before yielding an asyncpg-compatible connection (execute/fetchval/fetchrow).
    """

    def transaction(
        self, actor: UUID, store_id: UUID, *, readonly: bool = False
    ) -> AbstractAsyncContextManager[object]:
        ...


@dataclass(frozen=True)
class PublishAssetRecord:
    """Immutable publish JPEG metadata DTO returned to the approval layer."""

    id: UUID
    store_id: UUID
    job_id: UUID
    revision: int
    sns_attempt: int
    source_png_sha256: str
    asset_sha256: str
    object_key: str
    content_type: str
    byte_length: int
    width: int
    height: int
    stored_at: datetime | None
    reservation_expires_at: datetime | None = None
    revoked_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "PublishAssetRecord":
        asset_id = row["id"] if isinstance(row["id"], UUID) else UUID(str(row["id"]))
        store_id = row["store_id"] if isinstance(row["store_id"], UUID) else UUID(str(row["store_id"]))
        job_id = row["job_id"] if isinstance(row["job_id"], UUID) else UUID(str(row["job_id"]))
        object_key = row.get("object_key") or (
            f"stores/{store_id}/publish-jpegs/{asset_id}/{row['asset_sha256']}.jpg"
        )
        return cls(
            id=asset_id,
            store_id=store_id,
            job_id=job_id,
            revision=int(row["revision"]),
            sns_attempt=int(row["sns_attempt"]),
            source_png_sha256=str(row["source_png_sha256"]),
            asset_sha256=str(row["asset_sha256"]),
            object_key=str(object_key),
            content_type=str(row["content_type"]),
            byte_length=int(row["byte_length"]),
            width=int(row["width"]),
            height=int(row["height"]),
            stored_at=aware(row["stored_at"]) if row.get("stored_at") is not None else None,
            reservation_expires_at=(
                aware(row["reservation_expires_at"]) if row.get("reservation_expires_at") is not None else None
            ),
            revoked_at=aware(row["revoked_at"]) if row.get("revoked_at") is not None else None,
        )

    def to_api_dict(self, *, caption_sha256: str | None = None) -> dict:
        """Serialize to the owner /publish-asset response item shape."""
        payload = {
            "id": str(self.id),
            "store_id": str(self.store_id),
            "job_id": str(self.job_id),
            "revision": self.revision,
            "sns_attempt": self.sns_attempt,
            "source_png_sha256": self.source_png_sha256,
            "asset_sha256": self.asset_sha256,
            "content_type": self.content_type,
            "byte_length": self.byte_length,
            "width": self.width,
            "height": self.height,
            "preview_uri": f"/owner/stores/{self.store_id}/ad-jobs/{self.job_id}/instagram/publish-asset/content",
            "stored_at": None if self.stored_at is None else _utc_z(self.stored_at),
        }
        if caption_sha256 is not None:
            payload["caption_sha256"] = caption_sha256
        return payload


# ---------------------------------------------------------------------------
# R2PrivateStore Content-Addressed Binding & Artifact
# ---------------------------------------------------------------------------


@dataclass(frozen=True, repr=False)
class PublishAssetBinding:
    """Content-addressed binding matching #117 publish_jpeg.asset_key()."""

    store_id: UUID
    asset_id: UUID
    asset_sha256: str


@dataclass(frozen=True, repr=False)
class PublishAssetArtifact:
    """R2PrivateStore-compatible publish JPEG verifier (SOI/EOI, exact size, exact SHA-256)."""

    byte_length: int
    sha256: str
    content_type: str = "image/jpeg"

    def __post_init__(self) -> None:
        if (
            type(self.byte_length) is not int
            or not (4 <= self.byte_length <= MAX_PUBLISH_JPEG_BYTES)
            or self.content_type != "image/jpeg"
        ):
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")
        try:
            digest(self.sha256)
        except PublicationError:
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH") from None

    def object_key(self, binding: PublishAssetBinding) -> str:
        if (
            type(binding) is not PublishAssetBinding
            or not isinstance(binding.store_id, UUID)
            or not isinstance(binding.asset_id, UUID)
            or binding.asset_sha256 != self.sha256
        ):
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")
        return f"stores/{binding.store_id}/publish-jpegs/{binding.asset_id}/{binding.asset_sha256}.jpg"

    def verify(self, body: bytes, content_type: str) -> None:
        if (
            content_type != self.content_type
            or type(body) is not bytes
            or len(body) != self.byte_length
            or not body.startswith(JPEG_SOI)
            or not body.endswith(JPEG_EOI)
            or not hmac.compare_digest(hashlib.sha256(body).hexdigest(), self.sha256)
        ):
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")


async def fetch_private_jpeg_bytes(
    storage: R2PrivateStore,
    binding: PublishAssetBinding,
    artifact: PublishAssetArtifact,
    remaining: float,
) -> bytes:
    """Authenticated GET + byte/SHA-256 verification (supports both R2PrivateStore.fetch and _request)."""
    if hasattr(storage, "fetch") and callable(storage.fetch):
        body = await storage.fetch(binding, artifact, remaining)
    else:
        key = artifact.object_key(binding)
        async with asyncio.timeout(remaining):
            body = await storage._request("GET", key, artifact, b"", remaining)
        if body is None:
            raise ExecutionError("STORAGE_NOT_OBSERVED")
    artifact.verify(body, artifact.content_type)
    return body


# ---------------------------------------------------------------------------
# Scoped R2 Write Credentials Issuer Client & JPEG/R2 Env Settings
# ---------------------------------------------------------------------------


def _require_str(values: dict, name: str) -> str:
    raw = values.get(name)
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigurationError(f"{name} is required.")
    return raw.strip()


def _parse_int(values: dict, name: str, *, default: int, minimum: int, maximum: int) -> int:
    raw = (values.get(name) or "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        raise ConfigurationError(f"{name} must be an integer between {minimum} and {maximum}.") from None
    if not (minimum <= parsed <= maximum):
        raise ConfigurationError(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def _parse_float(values: dict, name: str, *, default: float, minimum: float, maximum: float) -> float:
    raw = (values.get(name) or "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError:
        raise ConfigurationError(f"{name} must be a number between {minimum} and {maximum}.") from None
    if not math.isfinite(parsed) or not (minimum <= parsed <= maximum):
        raise ConfigurationError(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def _validate_https_url(url: str, env_name: str, *, require_nonempty_path: bool = True) -> str:
    if any(ord(c) <= 32 or ord(c) >= 127 for c in url) or "?" in url or "#" in url or "\\" in url:
        raise ConfigurationError(f"{env_name} must be a valid HTTPS URL without query or fragment.")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or (parsed.port is not None and not 1 <= parsed.port <= 65535)
    ):
        raise ConfigurationError(f"{env_name} must be a valid HTTPS URL.")
    if require_nonempty_path and (not parsed.path or parsed.path == "/"):
        raise ConfigurationError(f"{env_name} must include an explicit endpoint path.")
    try:
        httpx.URL(url)
    except httpx.InvalidURL:
        raise ConfigurationError(f"{env_name} is not a valid URL.") from None
    return url


def _load_ssl_context(ca_path_str: str, env_name: str) -> ssl.SSLContext:
    path = Path(ca_path_str)
    if not path.is_absolute():
        raise ConfigurationError(f"{env_name} must be an absolute file path.")
    try:
        context = ssl.create_default_context(cafile=str(path))
    except (OSError, ValueError):
        raise ConfigurationError(f"{env_name} could not be loaded as a TLS CA bundle.") from None
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ConfigurationError(f"{env_name} must enforce certificate and hostname verification.")
    return context


@dataclass(frozen=True, repr=False)
class SNSPublishR2IssuerSettings:
    """Configuration for the internal object-scoped R2 write/read credential issuer."""

    endpoint: str
    ca_cert: Path
    service_bearer: str
    request_timeout: float = 2.0
    max_response_bytes: int = 65536
    max_connections: int = 4

    def __post_init__(self) -> None:
        _validate_https_url(self.endpoint, "SNS_PUBLISH_R2_ISSUER_URL", require_nonempty_path=True)
        if not isinstance(self.ca_cert, Path) or not self.ca_cert.is_absolute():
            raise ConfigurationError("SNS_PUBLISH_R2_ISSUER_CA_CERT must be an absolute path.")
        if (
            not isinstance(self.service_bearer, str)
            or not (16 <= len(self.service_bearer) <= 4096)
            or any(not 33 <= ord(c) <= 126 for c in self.service_bearer)
        ):
            raise ConfigurationError("SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER must be a valid printable secret token.")


class SNSPublishR2WriteIssuerClient:
    """TLS-verified client requesting object-scoped short-lived R2 WriteCredentials."""

    def __init__(
        self,
        settings: SNSPublishR2IssuerSettings,
        *,
        bucket: str,
        transport=None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.bucket = bucket
        self._transport = transport
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "SNSPublishR2WriteIssuerClient":
        if self._client is not None:
            raise PublicationError("PUBLICATION_UNAVAILABLE")
        context = await asyncio.to_thread(
            _load_ssl_context, str(self.settings.ca_cert), "SNS_PUBLISH_R2_ISSUER_CA_CERT"
        )
        limits = httpx.Limits(
            max_connections=self.settings.max_connections,
            max_keepalive_connections=self.settings.max_connections,
        )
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

    async def __call__(self, object_key: str, remaining: float) -> WriteCredentials:
        if self._client is None or remaining <= 0:
            raise PublicationError("PUBLICATION_UNAVAILABLE")
        timeout = min(self.settings.request_timeout, max(0.2, float(remaining)))
        marker = _private_request.set(True)
        try:
            async with asyncio.timeout(timeout):
                async with self._client.stream(
                    "POST",
                    self.settings.endpoint,
                    json={"bucket": self.bucket, "object_key": object_key},
                    headers={
                        "Authorization": "Bearer " + self.settings.service_bearer,
                        "Content-Type": "application/json",
                    },
                    timeout=timeout,
                ) as response:
                    if response.status_code != 200:
                        raise PublicationError("PUBLICATION_UNAVAILABLE")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw) + len(chunk) > self.settings.max_response_bytes:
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
            if type(data) is not dict or data.get("object_key") != object_key:
                raise ValueError()
            expiry_raw = data.get("expires_at")
            if not isinstance(expiry_raw, str) or _EXPIRY_RE.fullmatch(expiry_raw) is None:
                raise ValueError()
            expires_at = aware(datetime.fromisoformat(expiry_raw.replace("Z", "+00:00")))
            if expires_at <= self._clock():
                raise ValueError()
            creds = WriteCredentials(
                object_key=object_key,
                access_key_id=data["access_key_id"],
                secret_access_key=data["secret_access_key"],
                session_token=data["session_token"],
                expires_at=expires_at,
            )
            if any(
                type(v) is not str or not v or any(ord(c) < 33 or ord(c) > 126 for c in v)
                for v in (creds.access_key_id, creds.secret_access_key, creds.session_token)
            ):
                raise ValueError()
            return creds
        except (KeyError, TypeError, ValueError, UnicodeError):
            raise PublicationError("PUBLICATION_UNAVAILABLE") from None


@dataclass(frozen=True, repr=False)
class PublishJpegR2Settings:
    """Environment-validated settings for ONLY the JPEG conversion + R2 publish-asset layer."""

    llm_jpeg_origin: str
    llm_jpeg_convert_path: str
    llm_service_token: str
    llm_jpeg_ssl_context: ssl.SSLContext
    llm_jpeg_timeout_seconds: float
    llm_jpeg_concurrency: int
    publish_r2_endpoint: str
    publish_r2_bucket: str
    publish_r2_issuer: SNSPublishR2IssuerSettings
    reservation_seconds: int = 300


def load_publish_jpeg_r2_settings(env_file=None, environ=None) -> PublishJpegR2Settings:
    """Strictly validate JPEG conversion and R2 publish-asset env vars (Fail-Closed, no hardcoded path)."""
    values = _read_environment(env_file, environ)

    jpeg_origin_raw = _require_str(values, "LLM_PUBLISH_JPEG_ORIGIN")
    try:
        llm_jpeg_origin = sns_origin(jpeg_origin_raw)
    except PublicationError:
        raise ConfigurationError("LLM_PUBLISH_JPEG_ORIGIN must be a valid HTTPS origin.") from None

    jpeg_path_raw = _require_str(values, "LLM_PUBLISH_JPEG_CONVERT_PATH")
    if SAFE_PATH_RE.fullmatch(jpeg_path_raw) is None:
        raise ConfigurationError("LLM_PUBLISH_JPEG_CONVERT_PATH must be a safe absolute path configured via environment.")

    token_raw = _require_str(values, "LLM_SERVICE_TOKEN")
    try:
        llm_service_token = service_token(token_raw)
    except PublicationError:
        raise ConfigurationError("LLM_SERVICE_TOKEN must be at least 32 printable ASCII characters.") from None

    ca_raw = (values.get("LLM_PUBLISH_JPEG_CA_FILE") or values.get("SNS_LLM_CA_FILE") or "").strip()
    if not ca_raw:
        raise ConfigurationError("LLM_PUBLISH_JPEG_CA_FILE (or SNS_LLM_CA_FILE) is required.")
    llm_jpeg_ssl = _load_ssl_context(ca_raw, "LLM_PUBLISH_JPEG_CA_FILE")

    r2_endpoint_raw = _require_str(values, "SNS_PUBLISH_R2_ENDPOINT")
    parsed_r2 = urlsplit(r2_endpoint_raw)
    if (
        parsed_r2.scheme != "https"
        or _R2_HOST_RE.fullmatch(parsed_r2.netloc) is None
        or parsed_r2.path not in ("", "/")
        or "?" in r2_endpoint_raw
        or "#" in r2_endpoint_raw
    ):
        raise ConfigurationError("SNS_PUBLISH_R2_ENDPOINT must be https://<32hex>.r2.cloudflarestorage.com.")
    publish_r2_endpoint = r2_endpoint_raw.rstrip("/")

    publish_r2_bucket = _require_str(values, "SNS_PUBLISH_R2_BUCKET")
    if _R2_BUCKET_RE.fullmatch(publish_r2_bucket) is None or publish_r2_bucket == "quokka-dev-store-thumbnails":
        raise ConfigurationError("SNS_PUBLISH_R2_BUCKET must be a dedicated private publish JPEG bucket.")

    issuer_url = _require_str(values, "SNS_PUBLISH_R2_ISSUER_URL")
    issuer_ca = _require_str(values, "SNS_PUBLISH_R2_ISSUER_CA_CERT")
    issuer_bearer = _require_str(values, "SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER")
    _load_ssl_context(issuer_ca, "SNS_PUBLISH_R2_ISSUER_CA_CERT")
    publish_r2_issuer = SNSPublishR2IssuerSettings(
        endpoint=issuer_url,
        ca_cert=Path(issuer_ca),
        service_bearer=issuer_bearer,
    )

    return PublishJpegR2Settings(
        llm_jpeg_origin=llm_jpeg_origin,
        llm_jpeg_convert_path=jpeg_path_raw,
        llm_service_token=llm_service_token,
        llm_jpeg_ssl_context=llm_jpeg_ssl,
        llm_jpeg_timeout_seconds=_parse_float(
            values, "LLM_PUBLISH_JPEG_TIMEOUT_SECONDS", default=30.0, minimum=1.0, maximum=120.0
        ),
        llm_jpeg_concurrency=_parse_int(values, "SNS_PUBLISH_JPEG_CONCURRENCY", default=2, minimum=1, maximum=4),
        publish_r2_endpoint=publish_r2_endpoint,
        publish_r2_bucket=publish_r2_bucket,
        publish_r2_issuer=publish_r2_issuer,
        reservation_seconds=_parse_int(
            values, "SNS_PUBLISH_RESERVATION_SECONDS", default=300, minimum=30, maximum=1800
        ),
    )


# ---------------------------------------------------------------------------
# PublishAssetRepository & PublishAssetStoreService
# ---------------------------------------------------------------------------


class PublishAssetRepository:
    """SQL repository for sns_publish.publish_assets behind an injected PublishAssetDBSession.

    Does NOT manage DB roles, RLS policies, or approval records; callers inject
    an audited PublishAssetDBSession implementation.
    """

    def __init__(self, database: PublishAssetDBSession) -> None:
        self.database = database

    async def get_current(
        self,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        *,
        revision: int,
        sns_attempt: int,
        source_png_sha256: str,
    ) -> PublishAssetRecord | None:
        async with self.database.transaction(actor, store_id, readonly=True) as db:
            row = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE store_id=$1 AND job_id=$2 AND revision=$3
                  AND sns_attempt=$4 AND source_png_sha256=$5
                  AND stored_at IS NOT NULL AND revoked_at IS NULL
                """,
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
            )
            return PublishAssetRecord.from_row(dict(row)) if row is not None else None

    async def verify_completed(
        self,
        actor: UUID,
        store_id: UUID,
        asset_id: UUID,
        *,
        expected_sha256: str,
    ) -> PublishAssetRecord | None:
        async with self.database.transaction(actor, store_id, readonly=True) as db:
            row = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE id=$1 AND store_id=$2 AND asset_sha256=$3
                  AND stored_at IS NOT NULL AND revoked_at IS NULL
                """,
                asset_id,
                store_id,
                expected_sha256,
            )
            return PublishAssetRecord.from_row(dict(row)) if row is not None else None

    async def reserve(
        self,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        *,
        revision: int,
        sns_attempt: int,
        source_png_sha256: str,
        converted: ConvertedPublishJPEG,
        reservation_seconds: int = 300,
    ) -> tuple[PublishAssetRecord, bool]:
        """Reserve or reuse a pending row; returns (PublishAssetRecord, already_completed)."""
        async with self.database.transaction(actor, store_id, readonly=False) as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('sns_publish_asset:' || $1 || ':' || $2, 0))",
                str(store_id),
                str(job_id),
            )
            now = await db.fetchval("SELECT clock_timestamp()")
            existing = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE store_id=$1 AND job_id=$2 AND revision=$3
                  AND sns_attempt=$4 AND source_png_sha256=$5
                  AND revoked_at IS NULL
                FOR UPDATE
                """,
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
            )
            if existing is not None:
                if existing["stored_at"] is not None:
                    return PublishAssetRecord.from_row(dict(existing)), True
                if (
                    existing["reservation_expires_at"] > now
                    and existing["asset_sha256"] == converted.asset_sha256
                    and existing["byte_length"] == converted.byte_length
                    and existing["width"] == converted.width
                    and existing["height"] == converted.height
                ):
                    return PublishAssetRecord.from_row(dict(existing)), False
                await db.execute(
                    "UPDATE sns_publish.publish_assets SET revoked_at=clock_timestamp() "
                    "WHERE id=$1 AND revoked_at IS NULL",
                    existing["id"],
                )
            expires_at = now + timedelta(seconds=reservation_seconds)
            inserted = await db.fetchrow(
                """
                INSERT INTO sns_publish.publish_assets(
                    id, store_id, job_id, revision, sns_attempt,
                    source_png_sha256, asset_sha256, content_type,
                    byte_length, width, height, reservation_expires_at, created_by
                )
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                RETURNING *
                """,
                uuid4(),
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
                converted.asset_sha256,
                converted.content_type,
                converted.byte_length,
                converted.width,
                converted.height,
                expires_at,
                actor,
            )
            require(inserted is not None, "PUBLICATION_DATABASE_UNAVAILABLE")
            return PublishAssetRecord.from_row(dict(inserted)), False

    async def complete(
        self,
        actor: UUID,
        store_id: UUID,
        asset_id: UUID,
        *,
        expected_sha256: str,
    ) -> tuple[PublishAssetRecord, bool]:
        """Mark pending asset completed; returns (PublishAssetRecord, already_completed_by_peer)."""
        async with self.database.transaction(actor, store_id, readonly=False) as db:
            row = await db.fetchrow(
                """
                UPDATE sns_publish.publish_assets
                SET stored_at=clock_timestamp()
                WHERE id=$1 AND store_id=$2 AND asset_sha256=$3
                  AND stored_at IS NULL AND revoked_at IS NULL
                RETURNING *
                """,
                asset_id,
                store_id,
                expected_sha256,
            )
            if row is not None:
                return PublishAssetRecord.from_row(dict(row)), False
            current = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE id=$1 AND store_id=$2 AND asset_sha256=$3
                  AND stored_at IS NOT NULL AND revoked_at IS NULL
                """,
                asset_id,
                store_id,
                expected_sha256,
            )
            require(current is not None, "INPUT_CHANGED")
            return PublishAssetRecord.from_row(dict(current)), True


class PublishAssetStoreService:
    """Coordinates PNG -> JPEG conversion, R2PrivateStore.ensure() conditional PUT/412, and asset registration.

    Intended to be called by the approval/owner layer after ownership & confirmed
    source PNG authorization checks.
    """

    def __init__(
        self,
        *,
        repository: PublishAssetRepository,
        publish_storage: R2PrivateStore,
        processor: PublishJPEGProcessor,
        publish_read_storage: R2PrivateStore | None = None,
        reservation_seconds: int = 300,
        storage_timeout_seconds: float = 15.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository
        self.publish_storage = publish_storage
        self.publish_read_storage = publish_read_storage or publish_storage
        self.processor = processor
        self.reservation_seconds = reservation_seconds
        self.storage_timeout_seconds = storage_timeout_seconds
        self.clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    async def ensure_publish_asset(
        self,
        *,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        revision: int,
        sns_attempt: int,
        png_bytes: bytes,
        expected_png_sha256: str,
        recheck_access: Callable[[], Awaitable[bool]] | None = None,
        verify_existing_bytes: bool = True,
    ) -> tuple[PublishAssetRecord, bool]:
        """Idempotently convert, upload (If-None-Match: * + 412 GET verify), and register a publish JPEG."""
        existing = await self.repository.get_current(
            actor,
            store_id,
            job_id,
            revision=revision,
            sns_attempt=sns_attempt,
            source_png_sha256=expected_png_sha256,
        )
        if existing is not None:
            if verify_existing_bytes:
                binding = PublishAssetBinding(
                    store_id=store_id, asset_id=existing.id, asset_sha256=existing.asset_sha256
                )
                artifact = PublishAssetArtifact(
                    byte_length=existing.byte_length, sha256=existing.asset_sha256
                )
                try:
                    await fetch_private_jpeg_bytes(
                        self.publish_read_storage, binding, artifact, self.storage_timeout_seconds
                    )
                except ExecutionError:
                    raise PublicationError("PUBLICATION_UNAVAILABLE") from None
                rechecked = await self.repository.verify_completed(
                    actor, store_id, existing.id, expected_sha256=existing.asset_sha256
                )
                if rechecked is None:
                    raise PublicationError("PUBLICATION_NOT_FOUND")
                existing = rechecked
            if recheck_access is not None:
                ok = await recheck_access()
                if ok is not True:
                    raise PublicationError("PUBLICATION_NOT_FOUND")
            return existing, True

        try:
            converted = await self.processor.convert(png_bytes, expected_png_sha256=expected_png_sha256)
        except PublishJPEGError as exc:
            raise PublicationError(exc.code) from None

        async def require_current_input():
            if recheck_access is not None:
                require(await recheck_access() is True,"INPUT_CHANGED")

        # Conversion is an await boundary. Do not reserve or write a result whose
        # confirmed revision/attempt/PNG or current authority has already changed.
        await require_current_input()
        reserved, already_completed = await self.repository.reserve(
            actor,
            store_id,
            job_id,
            revision=revision,
            sns_attempt=sns_attempt,
            source_png_sha256=expected_png_sha256,
            converted=converted,
            reservation_seconds=self.reservation_seconds,
        )
        # Reservation may wait on another coordinator's transaction. Recheck
        # after that wait and before any R2 ensure/PUT, including peer completion.
        await require_current_input()
        if already_completed:
            return reserved, True

        binding = PublishAssetBinding(store_id=store_id, asset_id=reserved.id, asset_sha256=reserved.asset_sha256)
        artifact = PublishAssetArtifact(byte_length=converted.byte_length, sha256=converted.asset_sha256)
        write_deadline = reserved.reservation_expires_at or (
            self.clock() + timedelta(seconds=self.reservation_seconds)
        )
        try:
            await self.publish_storage.ensure(
                binding,
                artifact,
                converted.body,
                self.storage_timeout_seconds,
                write_deadline=write_deadline,
            )
        except ExecutionError:
            raise PublicationError("PUBLICATION_UNAVAILABLE") from None

        # A change during storage cannot undo a remote PUT. Keep the reservation
        # pending instead of marking stale bytes complete or deleting history.
        await require_current_input()
        completed, peer_completed = await self.repository.complete(
            actor, store_id, reserved.id, expected_sha256=reserved.asset_sha256
        )
        return completed, peer_completed

    async def read_verified_jpeg(
        self,
        *,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        revision: int,
        sns_attempt: int,
        source_png_sha256: str,
        recheck_access: Callable[[], Awaitable[bool]] | None = None,
    ) -> bytes:
        """Fetch verified publish JPEG bytes from R2 and discard if access/asset changed mid-read."""
        current = await self.repository.get_current(
            actor,
            store_id,
            job_id,
            revision=revision,
            sns_attempt=sns_attempt,
            source_png_sha256=source_png_sha256,
        )
        require(current is not None, "PUBLICATION_NOT_FOUND")

        binding = PublishAssetBinding(store_id=store_id, asset_id=current.id, asset_sha256=current.asset_sha256)
        artifact = PublishAssetArtifact(byte_length=current.byte_length, sha256=current.asset_sha256)
        try:
            body = await fetch_private_jpeg_bytes(
                self.publish_read_storage, binding, artifact, self.storage_timeout_seconds
            )
        except ExecutionError:
            raise PublicationError("PUBLICATION_UNAVAILABLE") from None

        # Post-I/O verification: discard bytes if asset was revoked or caller membership changed.
        rechecked_asset = await self.repository.verify_completed(
            actor, store_id, current.id, expected_sha256=current.asset_sha256
        )
        if rechecked_asset is None:
            raise PublicationError("PUBLICATION_NOT_FOUND")
        if recheck_access is not None:
            ok = await recheck_access()
            if ok is not True:
                raise PublicationError("PUBLICATION_NOT_FOUND")
        return body


@dataclass(repr=False)
class PublishJpegR2Components:
    """Assembled JPEG/R2 collaborators ready to be wired into the approval service."""

    settings: PublishJpegR2Settings
    publish_storage: R2PrivateStore
    llm_jpeg_client: LLMPublishJPEGClient
    processor: PublishJPEGProcessor

    def bind_store_service(self, database: PublishAssetDBSession, *, clock=None) -> PublishAssetStoreService:
        return PublishAssetStoreService(
            repository=PublishAssetRepository(database),
            publish_storage=self.publish_storage,
            publish_read_storage=self.publish_storage,
            processor=self.processor,
            reservation_seconds=self.settings.reservation_seconds,
            clock=clock,
        )


@asynccontextmanager
async def open_publish_jpeg_r2_components(
    *,
    settings: PublishJpegR2Settings,
    write_credentials_provider: Callable[[str, float], Awaitable[WriteCredentials]] | None = None,
    r2_transport=None,
    r2_issuer_transport=None,
    llm_jpeg_transport=None,
    clock: Callable[[], datetime] | None = None,
):
    """Open R2PrivateStore + SNSPublishR2WriteIssuerClient + LLMPublishJPEGClient + PublishJPEGProcessor."""
    now_fn = clock if clock is not None else lambda: datetime.now(timezone.utc)
    async with AsyncExitStack() as stack:
        if write_credentials_provider is None:
            creds_provider = await stack.enter_async_context(
                SNSPublishR2WriteIssuerClient(
                    settings.publish_r2_issuer,
                    bucket=settings.publish_r2_bucket,
                    transport=r2_issuer_transport,
                    clock=now_fn,
                )
            )
        else:
            creds_provider = write_credentials_provider

        publish_storage = await stack.enter_async_context(
            R2PrivateStore(
                settings.publish_r2_endpoint,
                settings.publish_r2_bucket,
                creds_provider,
                max_bytes=MAX_PUBLISH_JPEG_BYTES,
                transport=r2_transport,
                clock=now_fn,
            )
        )

        async def _token_provider() -> str:
            return settings.llm_service_token

        llm_jpeg_client = LLMPublishJPEGClient(
            settings.llm_jpeg_origin,
            convert_path=settings.llm_jpeg_convert_path,
            token_provider=_token_provider,
            timeout_seconds=settings.llm_jpeg_timeout_seconds,
            ssl_context=settings.llm_jpeg_ssl_context,
            transport=llm_jpeg_transport,
        )
        processor = PublishJPEGProcessor(llm_jpeg_client, concurrency=settings.llm_jpeg_concurrency)

        yield PublishJpegR2Components(
            settings=settings,
            publish_storage=publish_storage,
            llm_jpeg_client=llm_jpeg_client,
            processor=processor,
        )
