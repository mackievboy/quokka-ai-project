"""Opt-in thumbnail storage using object-scoped issuer credentials and verified TLS."""
from contextlib import asynccontextmanager
import os
import re

from app.owner_source_storage import OwnerSourceCredentials, _issuer_client
from app.services.ad_execution import ExecutionError
from app.services.storage import R2PrivateStore
from app.services.store_thumbnails import DEFAULT_THUMBNAIL_MAX_BYTES


class StoreThumbnailCredentials(OwnerSourceCredentials):
    bucket = "quokka-dev-store-thumbnails"
    upload_path = "/internal/r2/store-thumbnail-upload-credentials"
    key_pattern = re.compile(
        r"stores/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/"
        r"thumbnails/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jpg"
    )

    async def issue(self, key, remaining):
        # GetObject is needed to verify PUT and resolve an uncertain write.
        return await super().issue(key, remaining, upload=True)


@asynccontextmanager
async def create_thumbnail_storage():
    value = os.environ.get("THUMBNAIL_MAX_BYTES", str(DEFAULT_THUMBNAIL_MAX_BYTES))
    if re.fullmatch(r"[1-9][0-9]{0,7}", value) is None or not 1024 <= int(value) <= 16777216:
        raise ExecutionError("INVALID_STORAGE_CONFIGURATION")
    async with _issuer_client(
        "OWNER_THUMBNAIL_ISSUER_UPLOAD_BEARER",
        settings_prefix="OWNER_THUMBNAIL",
        credentials_type=StoreThumbnailCredentials,
    ) as issuer:
        async with R2PrivateStore(
            issuer.endpoint, issuer.bucket, issuer.issue, max_bytes=int(value),
        ) as storage:
            yield storage
