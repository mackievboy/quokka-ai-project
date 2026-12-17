"""Instagram publish JPEG conversion adapter and Backend Fail-Closed verifier.

Strictly isolated from #115 owner_source_assets:
- Verifies confirmed sns_final PNG SHA-256 and Instagram aspect ratio (4:5..1.91:1)
- Supports a configurable JSON+Base64 LLM conversion HTTP adapter (no hardcoded unagreed path)
  as well as a local Pillow converter implementing the same protocol
- Never trusts LLM output blindly: validates Base64 bounds before decoding and re-verifies
  JPEG magic SOI/EOI, <= 8,000,000 bytes, Pillow RGB re-decode, sRGB profile, EXIF orientation 1,
  aspect ratio (4:5..1.91:1), no upscale, no crop/padding, and server-computed SHA-256
"""
import asyncio
import base64
import binascii
from dataclasses import dataclass
import hashlib
import hmac
from io import BytesIO
import os
import re
from typing import Protocol

from app.services.r2_reader import _private_request
from app.services.sns_http import service_token, sns_http_client, sns_json_response, sns_origin
from app.services.sns_publication import PublicationError, canonical, digest, require

MAX_PUBLISH_JPEG_BYTES = 8_000_000
MAX_PUBLISH_JPEG_DIMENSION = 4096
MAX_BASE64_CHARS = ((MAX_PUBLISH_JPEG_BYTES + 2) // 3) * 4  # 10,666,668
MAX_CONVERT_RESPONSE_BYTES = 11_000_000
MAX_SOURCE_PNG_BYTES = 32 * 1024 * 1024
MAX_PIXEL_COUNT = 12_000_000
QUALITY_LADDER = (92, 85, 78, 70, 62)

PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
JPEG_SOI = b'\xff\xd8\xff'
JPEG_EOI = b'\xff\xd9'
BASE64_RE = re.compile(r'^[A-Za-z0-9+/]+={0,2}$')
SAFE_PATH_RE = re.compile(r'^/[A-Za-z0-9/_-]{1,200}$')


class PublishJPEGError(PublicationError):
    """Fail-closed publish JPEG conversion or verification error."""


@dataclass(frozen=True, repr=False)
class SourcePNGInfo:
    sha256: str
    byte_length: int
    width: int
    height: int


@dataclass(frozen=True, repr=False)
class ConvertedPublishJPEG:
    """Server-verified Instagram publish JPEG with server-computed SHA-256."""
    body: bytes
    asset_sha256: str
    byte_length: int
    width: int
    height: int
    content_type: str = 'image/jpeg'


class PublishJPEGConversionClient(Protocol):
    async def convert_png_to_jpeg(
        self,
        png_bytes: bytes,
        *,
        source_png_sha256: str,
        max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    ) -> bytes: ...


def _pillow():
    try:
        from PIL import Image, ImageCms, ImageFile, ImageOps
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            raise ValueError()
        return Image, ImageCms, ImageOps
    except (ImportError, ValueError):
        raise PublishJPEGError('PUBLICATION_UNAVAILABLE') from None


def is_instagram_ratio_supported(width: int, height: int) -> bool:
    """Exact integer ratio check: 4:5 <= width/height <= 1.91:1 without cropping."""
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        return False
    if width * 5 < height * 4:
        return False
    if width * 100 > height * 191:
        return False
    return True


def _is_same_aspect_ratio_no_crop_no_pad(
    width: int,
    height: int,
    source_width: int,
    source_height: int,
) -> bool:
    """Verify no upscale and aspect preservation without cropping or padding."""
    if width > source_width or height > source_height:
        return False
    if width == source_width and height == source_height:
        return True
    # Allow at most 1px integer rounding when scaled down proportionally.
    return abs(width * source_height - height * source_width) <= max(source_width, source_height)


def _check_srgb_profile(decoded, ImageCms) -> None:
    icc = decoded.info.get('icc_profile')
    if not icc:
        # Untrusted/missing ICC on RGB JPEG defaults to sRGB per Instagram/Web standard.
        return
    try:
        profile = ImageCms.ImageCmsProfile(BytesIO(icc))
        desc = (ImageCms.getProfileDescription(profile) or '').lower()
        color_space = getattr(profile.profile, 'xcolor_space', '').strip().upper()
    except Exception:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None
    if color_space != 'RGB' or 'srgb' not in desc:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')


def inspect_source_png(
    png_bytes: bytes,
    *,
    expected_png_sha256: str,
) -> SourcePNGInfo:
    """Validate confirmed sns_final PNG SHA-256, raster decodability, and Instagram ratio."""
    digest(expected_png_sha256)
    if (type(png_bytes) is not bytes
            or not (len(PNG_MAGIC) < len(png_bytes) <= MAX_SOURCE_PNG_BYTES)
            or not png_bytes.startswith(PNG_MAGIC)):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    actual_sha = hashlib.sha256(png_bytes).hexdigest()
    if not hmac.compare_digest(actual_sha, expected_png_sha256):
        raise PublishJPEGError('INPUT_CHANGED')

    Image, _, ImageOps = _pillow()
    try:
        with Image.open(BytesIO(png_bytes)) as opened:
            if opened.format != 'PNG' or getattr(opened, 'n_frames', 1) != 1:
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            width, height = opened.size
            if (
                width <= 0 or height <= 0
                or width > MAX_PUBLISH_JPEG_DIMENSION
                or height > MAX_PUBLISH_JPEG_DIMENSION
                or width * height > MAX_PIXEL_COUNT
            ):
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            opened.load()
            upright = ImageOps.exif_transpose(opened)
            width, height = upright.size
    except PublishJPEGError:
        raise
    except Exception:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None

    if not is_instagram_ratio_supported(width, height):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')

    return SourcePNGInfo(sha256=actual_sha, byte_length=len(png_bytes), width=width, height=height)


def verify_publish_jpeg_bytes(
    jpeg_bytes: bytes,
    *,
    source_width: int,
    source_height: int,
    max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
) -> ConvertedPublishJPEG:
    """Backend Fail-Closed verification of converted JPEG bytes. Server computes SHA-256."""
    if type(max_bytes) is not int or not (1024 <= max_bytes <= MAX_PUBLISH_JPEG_BYTES):
        raise ValueError('Explicit bounded max_bytes (1024..8000000) is required.')
    if (type(jpeg_bytes) is not bytes
            or not (4 <= len(jpeg_bytes) <= max_bytes)
            or not jpeg_bytes.startswith(JPEG_SOI)
            or not jpeg_bytes.endswith(JPEG_EOI)):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')

    Image, ImageCms, _ = _pillow()
    try:
        with Image.open(BytesIO(jpeg_bytes)) as decoded:
            if decoded.format != 'JPEG' or getattr(decoded, 'n_frames', 1) != 1:
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            if decoded.mode != 'RGB':
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            width, height = decoded.size
            if (
                width <= 0 or height <= 0
                or width > MAX_PUBLISH_JPEG_DIMENSION
                or height > MAX_PUBLISH_JPEG_DIMENSION
                or width * height > MAX_PIXEL_COUNT
            ):
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            exif = decoded.getexif()
            orientation = exif.get(274, 1) if exif else 1
            if orientation != 1:
                raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
            _check_srgb_profile(decoded, ImageCms)
            decoded.load()
    except PublishJPEGError:
        raise
    except Exception:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None

    if not is_instagram_ratio_supported(width, height):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    if not _is_same_aspect_ratio_no_crop_no_pad(width, height, source_width, source_height):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')

    asset_sha256 = hashlib.sha256(jpeg_bytes).hexdigest()
    return ConvertedPublishJPEG(
        body=jpeg_bytes,
        asset_sha256=asset_sha256,
        byte_length=len(jpeg_bytes),
        width=width,
        height=height,
        content_type='image/jpeg',
    )


def decode_base64_jpeg_payload(payload: object, *, max_bytes: int = MAX_PUBLISH_JPEG_BYTES) -> bytes:
    """Strictly validate JSON+Base64 conversion response before and after Base64 decoding."""
    if type(payload) is not dict:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    content_type = payload.get('content_type', 'image/jpeg')
    if content_type != 'image/jpeg':
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    b64_value = payload.get('jpeg_base64')
    if (type(b64_value) is not str
            or not b64_value
            or len(b64_value) > MAX_BASE64_CHARS
            or len(b64_value) % 4 != 0
            or BASE64_RE.fullmatch(b64_value) is None):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    try:
        raw = base64.b64decode(b64_value.encode('ascii'), validate=True)
    except (binascii.Error, ValueError):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None
    if not (4 <= len(raw) <= max_bytes):
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
    return raw


class LLMPublishJPEGClient:
    """Configurable JSON+Base64 HTTP client for LLM PNG -> Instagram publish JPEG conversion.

    Never hardcodes an unagreed path; callers supply convert_path from environment/config.
    """
    def __init__(
        self,
        origin: str,
        *,
        convert_path: str,
        token_provider,
        timeout_seconds: float = 30.0,
        ssl_context=None,
        transport=None,
    ):
        self.origin = sns_origin(origin)
        require(
            type(convert_path) is str and SAFE_PATH_RE.fullmatch(convert_path) is not None
            and callable(token_provider)
            and type(timeout_seconds) in (int, float) and 1 <= timeout_seconds <= 120,
            'INVALID_PUBLICATION_CONFIGURATION',
        )
        self.convert_path = convert_path
        self.token_provider = token_provider
        self.timeout_seconds = float(timeout_seconds)
        self.ssl_context = ssl_context
        self.transport = transport

    @classmethod
    def from_env(cls, *, token_provider, ssl_context=None, transport=None, environ=None):
        env = os.environ if environ is None else environ
        origin = env.get('LLM_PUBLISH_JPEG_ORIGIN', '').strip()
        convert_path = env.get('LLM_PUBLISH_JPEG_CONVERT_PATH', '').strip()
        return cls(
            origin,
            convert_path=convert_path,
            token_provider=token_provider,
            ssl_context=ssl_context,
            transport=transport,
        )

    async def convert_png_to_jpeg(
        self,
        png_bytes: bytes,
        *,
        source_png_sha256: str,
        max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    ) -> bytes:
        if type(png_bytes) is not bytes or not 0<len(png_bytes)<=5*1024*1024:
            raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
        if (type(source_png_sha256) is not str or re.fullmatch('[0-9a-f]{64}',source_png_sha256) is None
                or not hmac.compare_digest(hashlib.sha256(png_bytes).hexdigest(),source_png_sha256)):
            raise PublishJPEGError('INPUT_CHANGED')
        if type(max_bytes) is not int or not 4<=max_bytes<=MAX_PUBLISH_JPEG_BYTES:
            raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
        request_payload = {
            'expected_png_sha256': source_png_sha256,
            'png_base64': base64.b64encode(png_bytes).decode('ascii'),
        }
        body = canonical(request_payload) if len(png_bytes) < 40000 else (
            __import__('json').dumps(request_payload, separators=(',', ':'), allow_nan=False).encode('utf-8')
        )
        marker = _private_request.set(True)
        try:
            async with asyncio.timeout(self.timeout_seconds):
                token = service_token(await self.token_provider())
                async with sns_http_client(self.timeout_seconds, self.ssl_context, self.transport) as client:
                    async with client.stream(
                        'POST',
                        self.origin + self.convert_path,
                        content=body,
                        headers={
                            'Authorization': 'Bearer ' + token,
                            'Content-Type': 'application/json',
                            'Accept': 'application/json',
                            'Accept-Encoding': 'identity',
                        },
                    ) as response:
                        if response.status_code == 422:
                            raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
                        if response.status_code != 200:
                            raise PublishJPEGError('PUBLICATION_UNAVAILABLE')
                        data = await sns_json_response(response, MAX_CONVERT_RESPONSE_BYTES)
        except asyncio.CancelledError:
            raise
        except PublishJPEGError:
            raise
        except PublicationError:
            raise PublishJPEGError('PUBLICATION_UNAVAILABLE') from None
        except Exception:
            raise PublishJPEGError('PUBLICATION_UNAVAILABLE') from None
        finally:
            _private_request.reset(marker)

        raw=decode_base64_jpeg_payload(data,max_bytes=max_bytes)
        if (data.get('source_png_sha256')!=source_png_sha256
                or data.get('jpeg_sha256')!=hashlib.sha256(raw).hexdigest()
                or type(data.get('byte_length')) is not int or data['byte_length']!=len(raw)
                or any(type(data.get(key)) is not int or not 0<data[key]<=4096
                       for key in ('width','height'))):
            raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
        def dimensions():
            try:
                Image,_,_=_pillow()
                with Image.open(BytesIO(raw),formats=('JPEG',)) as image:
                    return image.size==(data['width'],data['height'])
            except Exception:
                return False
        if not await asyncio.to_thread(dimensions):
            raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')
        return raw


def _local_convert_png_to_jpeg_sync(
    png_bytes: bytes,
    *,
    max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    quality_ladder: tuple[int, ...] = QUALITY_LADDER,
) -> bytes:
    Image, ImageCms, ImageOps = _pillow()
    try:
        with Image.open(BytesIO(png_bytes)) as opened:
            opened.load()
            upright = ImageOps.exif_transpose(opened)
            icc = upright.info.get('icc_profile')
            working = upright
            if icc:
                try:
                    src_profile = ImageCms.ImageCmsProfile(BytesIO(icc))
                    srgb_profile = ImageCms.createProfile('sRGB')
                    if working.mode in ('RGB', 'RGBA'):
                        working = ImageCms.profileToProfile(
                            working, src_profile, srgb_profile, outputMode=working.mode,
                        )
                    elif working.mode == 'CMYK':
                        working = ImageCms.profileToProfile(
                            working, src_profile, srgb_profile, outputMode='RGB',
                        )
                except Exception:
                    working = upright
            has_alpha = (
                working.mode in ('RGBA', 'LA', 'PA')
                or (working.mode == 'P' and 'transparency' in working.info)
            )
            if has_alpha:
                rgba = working.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.getchannel('A'))
                rgb = bg
            else:
                rgb = working.convert('RGB')
    except PublishJPEGError:
        raise
    except Exception:
        raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED') from None

    for quality in quality_ladder:
        buf = BytesIO()
        try:
            rgb.save(buf, format='JPEG', quality=quality, optimize=True)
            candidate = buf.getvalue()
        except Exception:
            continue
        if len(candidate) <= max_bytes:
            return candidate
    raise PublishJPEGError('PUBLISH_IMAGE_UNSUPPORTED')


class LocalPillowPublishJPEGClient:
    """Offline/local Pillow converter implementing PublishJPEGConversionClient."""
    def __init__(self, *, quality_ladder: tuple[int, ...] = QUALITY_LADDER):
        if not quality_ladder or any(type(q) is not int or not (1 <= q <= 95) for q in quality_ladder):
            raise ValueError('Invalid quality_ladder.')
        self.quality_ladder = tuple(quality_ladder)

    async def convert_png_to_jpeg(
        self,
        png_bytes: bytes,
        *,
        source_png_sha256: str,
        max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    ) -> bytes:
        return await asyncio.to_thread(
            _local_convert_png_to_jpeg_sync,
            png_bytes,
            max_bytes=max_bytes,
            quality_ladder=self.quality_ladder,
        )


class PublishJPEGProcessor:
    """Bounded async pipeline: inspect PNG -> convert (LLM or local) -> Backend re-verify JPEG."""
    def __init__(
        self,
        client: PublishJPEGConversionClient | None = None,
        *,
        concurrency: int = 1,
        max_bytes: int = MAX_PUBLISH_JPEG_BYTES,
    ):
        if type(concurrency) is not int or not (1 <= concurrency <= 4):
            raise ValueError('Explicit bounded conversion concurrency (1..4) is required.')
        if type(max_bytes) is not int or not (1024 <= max_bytes <= MAX_PUBLISH_JPEG_BYTES):
            raise ValueError('Explicit bounded max_bytes (1024..8000000) is required.')
        self.client = client or LocalPillowPublishJPEGClient()
        self.max_bytes = max_bytes
        self._slots = asyncio.Semaphore(concurrency)
        self._running: set[asyncio.Task] = set()
        self._closed = False

    def _completed(self, task: asyncio.Task) -> None:
        self._running.discard(task)
        self._slots.release()
        if not task.cancelled():
            task.exception()

    async def _run_pipeline(self, png_bytes: bytes, expected_png_sha256: str) -> ConvertedPublishJPEG:
        src = await asyncio.to_thread(inspect_source_png, png_bytes, expected_png_sha256=expected_png_sha256)
        raw_jpeg = await self.client.convert_png_to_jpeg(
            png_bytes,
            source_png_sha256=src.sha256,
            max_bytes=self.max_bytes,
        )
        return await asyncio.to_thread(
            verify_publish_jpeg_bytes,
            raw_jpeg,
            source_width=src.width,
            source_height=src.height,
            max_bytes=self.max_bytes,
        )

    async def convert(self, png_bytes: bytes, *, expected_png_sha256: str) -> ConvertedPublishJPEG:
        if self._closed:
            raise PublishJPEGError('PUBLICATION_UNAVAILABLE')
        if self._slots.locked():
            raise PublishJPEGError('PUBLISH_CONVERSION_BUSY')
        await self._slots.acquire()
        try:
            task = asyncio.create_task(self._run_pipeline(png_bytes, expected_png_sha256))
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
