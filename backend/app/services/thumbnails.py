"""Bounded relay use case. No permission cache; release DB before external HTTP."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import re
import time
from uuid import UUID

class ImageNotFound(LookupError):
    pass

class ImageUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("Thumbnail is temporarily unavailable.")

class CredentialsExpired(RuntimeError):
    pass

@dataclass(frozen=True, repr=False)
class ThumbnailAsset:
    id: UUID
    store_id: UUID
    object_key: str
    content_type: str
    byte_length: int
    sha256: str

    def __post_init__(self):
        if (not isinstance(self.id, UUID) or not isinstance(self.store_id, UUID)
            or self.object_key != f"stores/{self.store_id}/thumbnails/{self.id}.jpg"
            or self.content_type != "image/jpeg" or type(self.byte_length) is not int
            or self.byte_length <= 0 or not isinstance(self.sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", self.sha256)):
            raise ImageUnavailable()

class Budget:
    def __init__(self, seconds):
        self.remaining = seconds

    @asynccontextmanager
    async def use(self):
        if self.remaining <= 0:
            raise ImageUnavailable()
        started = time.monotonic()
        try:
            async with asyncio.timeout(self.remaining):
                yield self.remaining
        finally:
            self.remaining -= time.monotonic() - started

@dataclass(repr=False)
class ThumbnailRuntime:
    repository: object
    issuer: object
    reader: object
    max_bytes: int
    clock: object = lambda: datetime.now(timezone.utc)

    def __post_init__(self):
        if type(self.max_bytes) is not int or self.max_bytes <= 0:
            raise ValueError("A positive thumbnail byte limit is required.")

    async def get(self, store_id, asset_id):
        db, issuance, reading = Budget(5), Budget(2), Budget(5)
        try:
            async with asyncio.timeout(15):
                async with db.use() as remaining:
                    asset = await self.repository.load(store_id, asset_id, remaining)
                if asset is None:
                    raise ImageNotFound()
                if (not isinstance(asset, ThumbnailAsset) or asset.id != asset_id
                    or asset.store_id != store_id or asset.byte_length > self.max_bytes):
                    raise ImageUnavailable()
                for attempt in range(2):
                    async with issuance.use() as remaining:
                        credentials = await self.issuer.issue_read(str(store_id), str(asset_id),
                                                                  remaining_seconds=remaining)
                    if credentials.object_key != asset.object_key:
                        raise ImageUnavailable()
                    try:
                        async with reading.use() as remaining:
                            body = await self.reader.read(asset, credentials, remaining)
                        break
                    except CredentialsExpired:
                        if attempt or self.clock() < credentials.expires_at:
                            raise ImageUnavailable() from None
                if (not isinstance(body, bytes) or len(body) != asset.byte_length
                    or not body.startswith(b"\xff\xd8") or not body.endswith(b"\xff\xd9")
                    or hashlib.sha256(body).hexdigest() != asset.sha256):
                    raise ImageUnavailable()
                # New transaction/snapshot after HTTP, so a mid-read revocation wins.
                async with db.use() as remaining:
                    current = await self.repository.load(store_id, asset_id, remaining)
                if current is None:
                    raise ImageNotFound()
                if current != asset:
                    raise ImageUnavailable()
                return body
        except (ImageNotFound, ImageUnavailable):
            raise
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ImageUnavailable() from None
