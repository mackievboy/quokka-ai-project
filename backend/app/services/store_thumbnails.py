"""Generate, upload, and verify EXIF-free public store thumbnails from private originals.

Never exposes private owner_source_assets directly or copies photo_asset_id as thumbnail_asset_id.
No database transaction or lock is held while performing R2 HTTP I/O or JPEG re-encoding.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from io import BytesIO
from uuid import UUID, uuid4

from app.security.store_access import OwnerUnavailable
from app.services.ad_execution import ExecutionError

DEFAULT_THUMBNAIL_MAX_DIMENSION = 1200
DEFAULT_THUMBNAIL_MAX_BYTES = 1048576
_QUALITY_STEPS = (85, 75, 65, 55)


def record_thumbnail_event(artifact, event):
    """Record only immutable candidate identifiers, never source bytes or secrets.

    An upload intent without a confirmed DB link must be reconciled with the DB
    before deletion, including after cancellation or an uncertain commit.
    """
    level = logging.WARNING if event.endswith('uncertain') or event == 'link_skipped' else logging.INFO
    logging.getLogger(__name__).log(
        level,
        'store_thumbnail event=%s store_id=%s asset_id=%s object_key=%s',
        event, artifact.store_id, artifact.asset_id,
        thumbnail_key(artifact.store_id, artifact.asset_id),
    )


def thumbnail_key(store_id: UUID, asset_id: UUID) -> str:
    if not isinstance(store_id, UUID) or not isinstance(asset_id, UUID):
        raise OwnerUnavailable()
    return f"stores/{store_id}/thumbnails/{asset_id}.jpg"


@dataclass(frozen=True, repr=False)
class RenderedThumbnail:
    body: bytes
    sha256: str
    byte_length: int
    width: int
    height: int
    content_type: str = "image/jpeg"


@dataclass(frozen=True, repr=False)
class PublicThumbnailArtifact:
    store_id: UUID
    asset_id: UUID
    content_type: str
    byte_length: int
    sha256: str
    width: int
    height: int

    def object_key(self, binding) -> str:
        if binding != (self.store_id, self.asset_id):
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")
        return thumbnail_key(self.store_id, self.asset_id)

    def verify(self, body, content_type) -> None:
        if (
            type(body) is not bytes
            or content_type != "image/jpeg"
            or self.content_type != "image/jpeg"
            or len(body) != self.byte_length
            or not body.startswith(b"\xff\xd8")
            or not body.endswith(b"\xff\xd9")
            or hashlib.sha256(body).hexdigest() != self.sha256
        ):
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")


@dataclass(frozen=True, repr=False)
class PreparedThumbnail:
    asset_id: UUID
    source_asset_id: UUID
    artifact: PublicThumbnailArtifact
    proof: dict


def render_public_thumbnail_jpeg(
    source_bytes: bytes,
    *,
    max_bytes: int = DEFAULT_THUMBNAIL_MAX_BYTES,
    max_dimension: int = DEFAULT_THUMBNAIL_MAX_DIMENSION,
) -> RenderedThumbnail:
    """Decode a verified private JPEG and re-encode a clean, EXIF-free public JPEG thumbnail."""
    if type(source_bytes) is not bytes or not source_bytes:
        raise ValueError("Source JPEG bytes are required.")
    if type(max_bytes) is not int or not 1024 <= max_bytes <= 16777216:
        raise ValueError("A bounded positive thumbnail byte limit is required.")
    if type(max_dimension) is not int or not 64 <= max_dimension <= 4096:
        raise ValueError("A bounded positive thumbnail dimension limit is required.")

    from PIL import Image, ImageFile, ImageOps

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise RuntimeError("Truncated image loading must remain disabled.")

    with Image.open(BytesIO(source_bytes)) as opened:
        if opened.format != "JPEG" or getattr(opened, "n_frames", 1) != 1:
            raise ValueError("Only single-frame JPEG originals can be converted.")
        transposed = ImageOps.exif_transpose(opened)
        rgb = transposed.convert("RGB")
        # Copy raw pixel data into a fresh image so no EXIF, ICC, XMP, or comment metadata carries over.
        clean = Image.new("RGB", rgb.size)
        clean.paste(rgb)

    if max(clean.size) > max_dimension:
        clean.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

    current = clean
    for _scale_round in range(5):
        width, height = current.size
        for quality in _QUALITY_STEPS:
            buffer = BytesIO()
            current.save(buffer, format="JPEG", quality=quality, optimize=True)
            encoded = buffer.getvalue()
            if (
                0 < len(encoded) <= max_bytes
                and encoded.startswith(b"\xff\xd8")
                and encoded.endswith(b"\xff\xd9")
                and 1 <= width <= 65535
                and 1 <= height <= 65535
            ):
                return RenderedThumbnail(
                    body=encoded,
                    sha256=hashlib.sha256(encoded).hexdigest(),
                    byte_length=len(encoded),
                    width=width,
                    height=height,
                )
        next_w = max(64, int(width * 0.75))
        next_h = max(64, int(height * 0.75))
        if (next_w, next_h) == (width, height):
            break
        current = current.resize((next_w, next_h), Image.Resampling.LANCZOS)

    raise ValueError("Could not encode public thumbnail within byte budget.")


class StoreThumbnailPublisher:
    """Publishes a new EXIF-free public thumbnail to R2 without holding any DB lock."""

    def __init__(
        self,
        source_downloader,
        thumbnail_storage,
        *,
        max_bytes: int = DEFAULT_THUMBNAIL_MAX_BYTES,
        max_dimension: int = DEFAULT_THUMBNAIL_MAX_DIMENSION,
        reservation_seconds: int = 120,
        clock=None,
    ):
        if type(max_bytes) is not int or not 1024 <= max_bytes <= 16777216:
            raise ValueError("A bounded positive thumbnail byte limit is required.")
        if type(reservation_seconds) is not int or not 1 <= reservation_seconds <= 86400:
            raise ValueError("A bounded reservation window is required.")
        self.source_downloader = source_downloader
        self.thumbnail_storage = thumbnail_storage
        self.max_bytes = max_bytes
        self.max_dimension = max_dimension
        self.reservation_seconds = reservation_seconds
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    async def publish_from_source(
        self,
        actor: UUID,
        store_id: UUID,
        source_asset_id: UUID,
        *,
        remaining: float,
    ) -> PreparedThumbnail:
        if not isinstance(store_id, UUID) or not isinstance(source_asset_id, UUID):
            raise OwnerUnavailable()
        if remaining <= 0:
            raise OwnerUnavailable()

        deadline = asyncio.get_running_loop().time() + remaining

        def left() -> float:
            return deadline - asyncio.get_running_loop().time()

        source_bytes = await self.source_downloader.download(
            actor, store_id, source_asset_id, remaining=left()
        )
        if left() <= 0:
            raise OwnerUnavailable()
        try:
            rendered = await asyncio.to_thread(
                render_public_thumbnail_jpeg,
                source_bytes,
                max_bytes=self.max_bytes,
                max_dimension=self.max_dimension,
            )
        except Exception:
            raise OwnerUnavailable() from None

        if left() <= 0:
            raise OwnerUnavailable()

        thumbnail_id = uuid4()
        while thumbnail_id == source_asset_id:
            thumbnail_id = uuid4()

        artifact = PublicThumbnailArtifact(
            store_id=store_id,
            asset_id=thumbnail_id,
            content_type=rendered.content_type,
            byte_length=rendered.byte_length,
            sha256=rendered.sha256,
            width=rendered.width,
            height=rendered.height,
        )
        record_thumbnail_event(artifact, 'upload_started')
        try:
            proof = await self.thumbnail_storage.ensure(
                (store_id, thumbnail_id),
                artifact,
                rendered.body,
                left(),
                write_deadline=self.clock() + timedelta(seconds=self.reservation_seconds),
            )
        except asyncio.CancelledError:
            record_thumbnail_event(artifact, 'upload_uncertain')
            raise
        except Exception:
            record_thumbnail_event(artifact, 'upload_uncertain')
            raise OwnerUnavailable() from None

        expected_key = thumbnail_key(store_id, thumbnail_id)
        if (
            type(proof) is not dict
            or proof.get("object_key") != expected_key
            or proof.get("content_type") != "image/jpeg"
            or proof.get("byte_length") != artifact.byte_length
            or proof.get("sha256") != artifact.sha256
        ):
            record_thumbnail_event(artifact, 'upload_uncertain')
            raise OwnerUnavailable()

        record_thumbnail_event(artifact, 'uploaded')

        return PreparedThumbnail(
            asset_id=thumbnail_id,
            source_asset_id=source_asset_id,
            artifact=artifact,
            proof=proof,
        )
