"""Opt-in conversion of a confirmed SNS PNG before JPEG approval and storage."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from struct import unpack_from
from zlib import crc32

from app.publishing.checks import check_image, jpeg_size

# The current Backend Post path already limits its SNS input to 5 MiB.
MAX_SOURCE_BYTES = 5 * 1024 * 1024
MAX_SOURCE_PIXELS = 16_000_000
MAX_SOURCE_DIMENSION = 8192


class JpegConversionError(ValueError):
    """A conversion could not produce an eligible publication asset."""


@dataclass(frozen=True, repr=False)
class PublicationJpeg:
    body: bytes
    source_png_sha256: str
    jpeg_sha256: str
    width: int
    height: int


def _validate_png_chunks(source: bytes) -> None:
    signature = b"\x89PNG\r\n\x1a\n"
    if not source.startswith(signature):
        raise JpegConversionError("SOURCE_PNG_INVALID")

    view = memoryview(source)
    offset = len(signature)
    while offset + 12 <= len(view):
        length, chunk_type = unpack_from(">I4s", view, offset)
        crc_offset = offset + 8 + length
        next_offset = crc_offset + 4
        if next_offset > len(view):
            break
        expected_crc, = unpack_from(">I", view, crc_offset)
        if crc32(view[offset + 4:crc_offset]) != expected_crc:
            break
        if chunk_type == b"IHDR" and offset == len(signature) and length == 13:
            depth, color_type = unpack_from("BB", view, offset + 16)
            # Pillow reduces 16-bit alpha to 8 bits before getextrema can inspect it.
            if depth == 16 and color_type in (4, 6):
                raise JpegConversionError("SOURCE_ALPHA_UNSUPPORTED")
        if chunk_type == b"IEND":
            if length == 0 and next_offset == len(view):
                return
            break
        offset = next_offset

    raise JpegConversionError("SOURCE_PNG_INVALID")


def convert_sns_png(source: bytes, *, expected_png_sha256: str) -> PublicationJpeg:
    """Convert the approved PNG without resizing, cropping or padding.

    The caller supplies the digest of the confirmed SNS result. Persist the
    resulting JPEG once and bind its digest to the separate publication approval.
    """
    if type(source) is not bytes or not source:
        raise JpegConversionError("SOURCE_PNG_INVALID")
    if len(source) > MAX_SOURCE_BYTES:
        raise JpegConversionError("SOURCE_TOO_LARGE")
    source_digest = sha256(source).hexdigest()
    if source_digest != expected_png_sha256:
        raise JpegConversionError("SOURCE_HASH_MISMATCH")

    try:
        from PIL import Image
    except ImportError:
        raise JpegConversionError("JPEG_CONVERTER_UNAVAILABLE") from None

    _validate_png_chunks(source)
    try:
        with Image.open(BytesIO(source), formats=("PNG",)) as image:
            width, height = image.size
            if width <= 0 or height <= 0:
                raise JpegConversionError("SOURCE_PNG_INVALID")
            if width > MAX_SOURCE_DIMENSION or height > MAX_SOURCE_DIMENSION or width * height > MAX_SOURCE_PIXELS:
                raise JpegConversionError("SOURCE_TOO_LARGE")
            if width * 5 < height * 4 or width * 100 > height * 191:
                raise JpegConversionError("PUBLISH_IMAGE_UNSUPPORTED")
            if image.n_frames != 1:
                raise JpegConversionError("SOURCE_PNG_INVALID")
            # PNG can mark transparency in metadata even in RGB or palette mode.
            with image.convert("RGBA") as rgba:
                with rgba.getchannel("A") as alpha:
                    if alpha.getextrema() != (255, 255):
                        raise JpegConversionError("SOURCE_ALPHA_UNSUPPORTED")
                with rgba.convert("RGB") as rgb:
                    rgb.info.clear()
                    output = BytesIO()
                    rgb.save(output, "JPEG", quality=92, subsampling=0)
    except Image.DecompressionBombError:
        raise JpegConversionError("SOURCE_TOO_LARGE") from None
    except JpegConversionError:
        raise
    except (OSError, SyntaxError, ValueError):
        raise JpegConversionError("SOURCE_PNG_INVALID") from None

    body = output.getvalue()
    if check_image(body) or jpeg_size(body) != (width, height):
        raise JpegConversionError("PUBLISH_IMAGE_UNSUPPORTED")
    return PublicationJpeg(body, source_digest, sha256(body).hexdigest(), width, height)
