"""Convert a confirmed sns_final PNG into an Instagram-compliant publish JPEG.

Strictly isolated from #115 owner_source_assets. Performs CPU-bound Pillow
decoding/encoding off the event loop with a bounded concurrency semaphore and
never performs arbitrary cropping, network I/O, or database access.
"""
import asyncio
from dataclasses import dataclass
import hashlib
import hmac
from io import BytesIO

from app.services.sns_publication import PublicationError, digest

MAX_PUBLISH_JPEG_BYTES = 8_000_000
MAX_SOURCE_PNG_BYTES = 32 * 1024 * 1024
MAX_PIXEL_COUNT = 50_000_000
QUALITY_LADDER = (92, 85, 78, 70, 62)
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
JPEG_SOI = b'\xff\xd8\xff'
JPEG_EOI = b'\xff\xd9'


class PublishJPEGError(PublicationError):
    """Fail-closed publish JPEG conversion error."""


@dataclass(frozen=True, repr=False)
class ConvertedPublishJPEG:
    """Server-produced Instagram publish JPEG and server-computed SHA-256."""
    body: bytes
    asset_sha256: str
    byte_length: int
    width: int
    height: int
    content_type: str = 'image/jpeg'


def _pillow():
    try:
        from PIL import Image, ImageCms, ImageFile, ImageOps
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            raise ValueError()
        return Image, ImageCms, ImageOps
    except (ImportError, ValueError):
        raise PublishJPEGError('PUBLICATION_UNAVAILABLE') from None


def _is_instagram_ratio_supported(width: int, height: int) -> bool:
    """Exact rational check for Instagram aspect ratio [4:5, 1.91:1] without cropping."""
    if width <= 0 or height <= 0:
        return False
    return width * 5 >= height * 4 and width * 100 <= height * 191


def _to_srgb_rgb(image, Image, ImageCms):
    """Normalize ICC profile to sRGB and composite any alpha onto white RGB."""
    icc = image.info.get('icc_profile')
    working = image
    if icc:
        try:
            src_profile = ImageCms.ImageCmsProfile(BytesIO(icc))
            srgb_profile = ImageCms.createProfile('sRGB')
            if working.mode in ('RGB', 'RGBA'):
                working = ImageCms.profileToProfile(working, src_profile, srgb_profile, outputMode=working.mode)
            elif working.mode in ('CMYK',):
                working = ImageCms.profileToProfile(working, src_profile, srgb_profile, outputMode='RGB')
        except Exception:
            # Fall back to standard Pillow RGB conversion if embedded profile is malformed.
            working = image

    has_alpha = (
        working.mode in ('RGBA', 'LA', 'PA')
        or (working.mode == 'P' and 'transparency' in working.info)
    )
    if has_alpha:
        rgba = working.convert('RGBA')
        background = Image.new('RGB', rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel('A'))
        return background
    return working.convert('RGB')


def _verify_encoded_jpeg(jpeg_bytes: bytes, expected_width: int, expected_height: int,
                         max_bytes: int, Image) -> None:
    if (type(jpeg_bytes) is not bytes
            or not (4 <= len(jpeg_bytes) <= max_bytes)
            or not jpeg_bytes.startswith(JPEG_SOI)
            or not jpeg_bytes.endswith(JPEG_EOI)):
        raise ValueError('Invalid JPEG markers or byte size.')
    with Image.open(BytesIO(jpeg_bytes)) as decoded:
        if decoded.format != 'JPEG' or decoded.mode != 'RGB':
            raise ValueError('Decoded output is not RGB JPEG.')
        if getattr(decoded, 'n_frames', 1) != 1:
            raise ValueError('Multi-frame JPEG is unsupported.')
        if decoded.size != (expected_width, expected_height):
            raise ValueError('Decoded dimensions changed unexpectedly.')
        exif = decoded.getexif()
        orientation = exif.get(274, 1) if exif else 1
        if orientation != 1:
            raise ValueError('Publish JPEG must have upright EXIF orientation 1.')
        decoded.load()


def convert_sns_png_to_publish_jpeg(
    png_bytes: bytes,
    *,
    expected_png_sha256: str | None = None,
    max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    quality_ladder: tuple[int, ...] = QUALITY_LADDER,
) -> ConvertedPublishJPEG:
    """Convert confirmed sns_final PNG bytes into a verified sRGB JPEG <= 8,000,000 bytes."""
    if (type(max_bytes) is not int or not (1024 <= max_bytes <= MAX_PUBLISH_JPEG_BYTES)
            or not quality_ladder
            or any(type(q) is not int or not (1 <= q <= 95) for q in quality_ladder)):
        raise ValueError('Explicit bounded publish JPEG conversion settings are required.')
    if (type(png_bytes) is not bytes or not (len(PNG_MAGIC) < len(png_bytes) <= MAX_SOURCE_PNG_BYTES)
            or not png_bytes.startswith(PNG_MAGIC)):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    if expected_png_sha256 is not None:
        digest(expected_png_sha256)
        actual_png_sha = hashlib.sha256(png_bytes).hexdigest()
        if not hmac.compare_digest(actual_png_sha, expected_png_sha256):
            raise PublishJPEGError('INPUT_CHANGED')

    Image, ImageCms, ImageOps = _pillow()
    try:
        with Image.open(BytesIO(png_bytes)) as opened:
            if opened.format != 'PNG' or getattr(opened, 'n_frames', 1) != 1:
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            width, height = opened.size
            if width <= 0 or height <= 0 or width * height > MAX_PIXEL_COUNT:
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            opened.load()
            upright = ImageOps.exif_transpose(opened)
            width, height = upright.size
            if not _is_instagram_ratio_supported(width, height):
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            rgb = _to_srgb_rgb(upright, Image, ImageCms)
    except PublishJPEGError:
        raise
    except Exception:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None

    for quality in quality_ladder:
        buffer = BytesIO()
        try:
            rgb.save(buffer, format='JPEG', quality=quality, optimize=True)
            candidate = buffer.getvalue()
        except Exception:
            continue
        if len(candidate) > max_bytes:
            continue
        try:
            _verify_encoded_jpeg(candidate, width, height, max_bytes, Image)
        except Exception:
            continue
        asset_sha256 = hashlib.sha256(candidate).hexdigest()
        return ConvertedPublishJPEG(
            body=candidate,
            asset_sha256=asset_sha256,
            byte_length=len(candidate),
            width=width,
            height=height,
            content_type='image/jpeg',
        )

    raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')


class PublishJPEGConverter:
    """Bounded async CPU executor for PNG -> Instagram publish JPEG conversion.

    Cancelling an HTTP request does not release the semaphore slot until the
    worker thread completes, preventing concurrent slot exhaustion bypass.
    """
    def __init__(self, *, concurrency: int = 1, max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
                 quality_ladder: tuple[int, ...] = QUALITY_LADDER):
        if type(concurrency) is not int or not (1 <= concurrency <= 4):
            raise ValueError('Explicit bounded conversion concurrency (1..4) is required.')
        if (type(max_bytes) is not int or not (1024 <= max_bytes <= MAX_PUBLISH_JPEG_BYTES)
                or not quality_ladder
                or any(type(q) is not int or not (1 <= q <= 95) for q in quality_ladder)):
            raise ValueError('Explicit bounded publish JPEG conversion settings are required.')
        self.max_bytes = max_bytes
        self.quality_ladder = tuple(quality_ladder)
        self._slots = asyncio.Semaphore(concurrency)
        self._running: set[asyncio.Task] = set()
        self._closed = False

    def _completed(self, task: asyncio.Task) -> None:
        self._running.discard(task)
        self._slots.release()
        if not task.cancelled():
            task.exception()

    async def convert(self, png_bytes: bytes, *, expected_png_sha256: str | None = None) -> ConvertedPublishJPEG:
        if self._closed:
            raise PublishJPEGError('PUBLICATION_UNAVAILABLE')
        if self._slots.locked():
            raise PublishJPEGError('PUBLISH_CONVERSION_BUSY')
        await self._slots.acquire()
        try:
            task = asyncio.create_task(asyncio.to_thread(
                convert_sns_png_to_publish_jpeg,
                png_bytes,
                expected_png_sha256=expected_png_sha256,
                max_bytes=self.max_bytes,
                quality_ladder=self.quality_ladder,
            ))
        except BaseException:
            self._slots.release()
            raise
        self._running.add(task)
        task.add_done_callback(self._completed)
        return await asyncio.shield(task)

    async def aclose(self) -> None:
        self._closed = True
        if self._running:
            await asyncio.shield(asyncio.gather(*tuple(self._running), return_exceptions=True))
