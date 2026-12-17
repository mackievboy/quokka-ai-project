"""Inspect an original upload without modifying it or granting asset ownership.

This is a synchronous CPU boundary. HTTP callers must bound concurrent decoder
work and run it off the event loop, before opening a database transaction. No
HTTP contract, storage key, asset ID or execution approval is defined here.
"""
import asyncio
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
from io import BytesIO


class SourceJPEGError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('The original photo could not be validated.')


@dataclass(frozen=True)
class SourceJPEGLimits:
    max_bytes: int
    max_width: int
    max_height: int
    max_pixels: int

    def __post_init__(self):
        for value, maximum in ((self.max_bytes, 10 * 1024 * 1024),
                               (self.max_width, 65535), (self.max_height, 65535),
                               (self.max_pixels, 50_000_000)):
            if type(value) is not int or not 0 < value <= maximum:
                raise ValueError('Explicit bounded JPEG limits are required.')


@dataclass(frozen=True, repr=False)
class InspectedJPEG:
    """Request-owned original bytes and server-computed metadata, not authority."""
    body: bytes
    sha256: str
    byte_length: int
    width: int
    height: int
    content_type: str = 'image/jpeg'


def _decoder():
    try:
        if (version('Pillow'), version('quokka-image-validation')) != ('11.1.0', '0.1.0rc1'):
            raise ValueError()
        from PIL import Image, ImageFile
        from quokka_image_validation import verify_bytes
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            raise ValueError()
        return Image, verify_bytes
    except (ImportError, ValueError):
        raise SourceJPEGError('SOURCE_JPEG_DECODER_UNAVAILABLE') from None


def _check_input(body, content_type, limits):
    if type(limits) is not SourceJPEGLimits:
        raise ValueError('Explicit bounded JPEG limits are required.')
    limits.__post_init__()
    if type(body) is not bytes or not body or content_type != 'image/jpeg':
        raise SourceJPEGError('INVALID_SOURCE_JPEG')
    if len(body) > limits.max_bytes:
        raise SourceJPEGError('SOURCE_JPEG_TOO_LARGE')


def inspect_source_jpeg(body, *, content_type, limits):
    """Use the approved Image decoder; retain bytes, EXIF and encoded geometry.

    Never rotate, resize, strip metadata or recompress the original. Width and
    height describe the encoded raster, matching the Image verifier. Upload
    completion, current store authority and R2 integrity are separate gates.
    """
    _check_input(body, content_type, limits)
    Image, verify_bytes = _decoder()
    try:
        with Image.open(BytesIO(body)) as image:
            width, height = image.size
            if (image.format != 'JPEG' or getattr(image, 'n_frames', 1) != 1
                    or not 0 < width <= limits.max_width
                    or not 0 < height <= limits.max_height
                    or width * height > limits.max_pixels):
                raise ValueError()
        sha256 = hashlib.sha256(body).hexdigest()
        metadata = dict(content_type='image/jpeg', byte_length=len(body),
                        sha256=sha256, width=width, height=height)
        verify_bytes(metadata, body, content_type='image/jpeg', content_length=len(body))
    except Exception:
        raise SourceJPEGError('INVALID_SOURCE_JPEG') from None
    return InspectedJPEG(body, sha256, len(body), width, height)


class SourceJPEGDecoder:
    """Bound CPU work, including work whose requesting coroutine was cancelled.

    One instance belongs to one application/event loop, not one request. No
    waiting queue is created when all slots are occupied. Close during lifespan
    shutdown to drain in-flight decoder threads; do not hold a DB transaction.
    """
    def __init__(self, limits, *, concurrency):
        if type(limits) is not SourceJPEGLimits or type(concurrency) is not int or not 1 <= concurrency <= 4:
            raise ValueError('Explicit bounded JPEG decoder capacity is required.')
        limits.__post_init__()
        self.limits = limits
        self._slots = asyncio.Semaphore(concurrency)
        self._running = set()
        self._closed = False

    def _completed(self, task):
        self._running.discard(task)
        self._slots.release()
        if not task.cancelled():
            task.exception()  # Retrieve errors even if the HTTP caller left.

    async def inspect(self, body, *, content_type):
        _check_input(body, content_type, self.limits)
        if self._closed:
            raise SourceJPEGError('SOURCE_JPEG_DECODER_UNAVAILABLE')
        if self._slots.locked():
            raise SourceJPEGError('SOURCE_JPEG_BUSY')
        # No intervening suspension between locked() and acquire() on this loop.
        await self._slots.acquire()
        try:
            task = asyncio.create_task(asyncio.to_thread(
                inspect_source_jpeg, body, content_type=content_type, limits=self.limits))
        except BaseException:
            self._slots.release()
            raise
        self._running.add(task)
        task.add_done_callback(self._completed)
        # Cancelling an HTTP request cannot stop a running decoder thread. Its
        # slot remains held until the actual worker finishes, preventing bypass.
        return await asyncio.shield(task)

    async def aclose(self):
        self._closed = True
        if self._running:
            await asyncio.shield(asyncio.gather(*tuple(self._running), return_exceptions=True))
