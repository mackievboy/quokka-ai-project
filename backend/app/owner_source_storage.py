"""Private R2 source-storage adapter for the management API and worker."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
import os
import re
import ssl
from urllib.parse import urlsplit

from app.services.ad_execution import ExecutionError
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings
from app.services.storage import R2PrivateStore, WriteCredentials

SOURCE_BUCKET = "quokka-dev-owner-sources"
UPLOAD_PATH = "/internal/r2/owner-source-upload-credentials"
READ_PATH = "/internal/r2/owner-source-read-credentials"
MAX_BYTES = 10 * 1024 * 1024
KEY_PATTERN = re.compile(
    r"stores/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/"
    r"sources/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jpg"
)
RESPONSE_FIELDS = {
    "bucket", "r2_endpoint", "object_key", "access_key_id",
    "secret_access_key", "session_token", "expires_at",
}
EXPIRY_MARGIN = timedelta(seconds=5)
MAX_LIFETIME = timedelta(seconds=125)


class OwnerSourceCredentials:
    key_pattern = KEY_PATTERN
    bucket = SOURCE_BUCKET
    upload_path = UPLOAD_PATH
    read_path = READ_PATH

    def __init__(self, http, bearer, endpoint, *, clock=None):
        self.http = http
        self._bearer = bearer
        self.endpoint = endpoint
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    async def issue(self, key, remaining, *, upload):
        match = self.key_pattern.fullmatch(key) if isinstance(key, str) else None
        if match is None:
            raise ExecutionError("INVALID_STORAGE_CREDENTIALS")
        store_id, asset_id = match.groups()
        # This is the private issuer's configured service token. R2 sessions
        # have a separate, validated expiration time.
        credential = ServiceCredential(self._bearer, self.clock() + timedelta(seconds=5))
        response = await self.http.request(
            "POST", self.upload_path if upload else self.read_path,
            remaining=remaining, credential=credential,
            payload={"store_id": store_id, "asset_id": asset_id},
            require_no_store=True,
        )
        try:
            if (set(response) != RESPONSE_FIELDS or response["object_key"] != key
                    or response["bucket"] != self.bucket or response["r2_endpoint"] != self.endpoint):
                raise ValueError()
            expires = response["expires_at"]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", expires) is None:
                raise ValueError()
            expiry = datetime.fromisoformat(expires)
            if not EXPIRY_MARGIN < expiry - self.clock() <= MAX_LIFETIME:
                raise ValueError()
            access, secret, token = (response[name] for name in
                                     ("access_key_id", "secret_access_key", "session_token"))
            if (re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", access) is None
                    or re.fullmatch(r"[0-9a-f]{64}", secret) is None
                    or re.fullmatch(r"[A-Za-z0-9+/=]{1,8192}", token) is None):
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            raise ExecutionError("INVALID_STORAGE_CREDENTIALS") from None
        return WriteCredentials(key, access, secret, token, expiry)


class ManagementSourceStore(R2PrivateStore):
    """Use read-only credentials for downloads and upload credentials for ensure."""

    def __init__(self, endpoint, credentials, upload_store):
        super().__init__(endpoint, SOURCE_BUCKET, credentials, max_bytes=MAX_BYTES)
        self._upload_store = upload_store

    async def ensure(self, binding, artifact, body, remaining, *, write_deadline):
        return await self._upload_store.ensure(
            binding, artifact, body, remaining, write_deadline=write_deadline,
        )


@asynccontextmanager
async def _issuer_client(bearer_setting, *, settings_prefix="OWNER_SOURCE", credentials_type=OwnerSourceCredentials):
    try:
        endpoint = os.environ[settings_prefix + "_R2_ENDPOINT"].removesuffix("/")
        if re.fullmatch(r"https://[0-9a-f]{32}\.r2\.cloudflarestorage\.com", endpoint) is None:
            raise ValueError()
        origin = os.environ[settings_prefix + "_ISSUER_ORIGIN"]
        if urlsplit(origin).path not in ("", "/"):
            raise ValueError()
        bearer = os.environ[bearer_setting]
        if re.fullmatch(r"[A-Za-z0-9._~+/=-]{32,128}", bearer) is None:
            raise ValueError()
        cafile = os.environ[settings_prefix + "_ISSUER_CA_CERT"]
        if not cafile:
            raise ValueError()
        tls_context = await asyncio.to_thread(ssl.create_default_context, cafile=cafile)
        settings = ServiceHTTPSettings(
            origin, timeout_seconds=3, connect_seconds=2, max_request_bytes=512,
            max_response_bytes=12288, max_connections=4, tls_context=tls_context,
        )
    except (KeyError, TypeError, ValueError, OSError):
        raise ExecutionError("INVALID_STORAGE_CONFIGURATION") from None
    async with ServiceHTTP(settings) as http:
        yield credentials_type(http, bearer, endpoint)


@asynccontextmanager
async def create_management_storage():
    """Factory configured by OWNER_SOURCE_STORAGE_FACTORY on the #115 runtime."""
    async with _issuer_client("OWNER_SOURCE_ISSUER_UPLOAD_BEARER") as issuer:
        async with R2PrivateStore(
            issuer.endpoint, SOURCE_BUCKET, partial(issuer.issue, upload=True), max_bytes=MAX_BYTES,
        ) as upload_store:
            async with ManagementSourceStore(
                issuer.endpoint, partial(issuer.issue, upload=False), upload_store,
            ) as storage:
                yield storage


@asynccontextmanager
async def create_worker_read_storage():
    """Supply this storage's fetch to the worker after resolving its DB binding."""
    async with _issuer_client("OWNER_SOURCE_ISSUER_READ_BEARER") as issuer:
        async with R2PrivateStore(
            issuer.endpoint, SOURCE_BUCKET, partial(issuer.issue, upload=False), max_bytes=MAX_BYTES,
        ) as storage:
            yield storage
