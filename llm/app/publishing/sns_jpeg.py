"""Opt-in conversion of a confirmed SNS PNG before JPEG approval and storage."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from struct import unpack_from
from zlib import crc32, decompressobj, error as ZlibError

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


def _validate_png_chunks(source: bytes) -> dict[bytes, bytes]:
    signature = b"\x89PNG\r\n\x1a\n"
    if not source.startswith(signature):
        raise JpegConversionError("SOURCE_PNG_INVALID")

    view = memoryview(source)
    offset = len(signature)
    metadata = {}
    seen_pixels = False
    while offset + 12 <= len(view):
        length, chunk_type = unpack_from(">I4s", view, offset)
        crc_offset = offset + 8 + length
        next_offset = crc_offset + 4
        if next_offset > len(view):
            break
        expected_crc, = unpack_from(">I", view, crc_offset)
        if crc32(view[offset + 4:crc_offset]) != expected_crc:
            break
        if offset == len(signature) and chunk_type != b"IHDR":
            raise JpegConversionError("SOURCE_PNG_INVALID")
        if chunk_type == b"IHDR":
            if offset != len(signature) or length != 13:
                raise JpegConversionError("SOURCE_PNG_INVALID")
            metadata[b"IHDR"] = bytes(view[offset + 8:crc_offset])
        if chunk_type in (b"cICP", b"mDCv", b"cLLi"):
            raise JpegConversionError("SOURCE_PNG_INVALID")
        if chunk_type in (b"eXIf", b"iCCP", b"sRGB", b"gAMA", b"cHRM", b"tRNS"):
            if chunk_type in metadata or (seen_pixels and chunk_type != b"eXIf"):
                raise JpegConversionError("SOURCE_PNG_INVALID")
            metadata[chunk_type] = bytes(view[offset + 8:crc_offset])
        if chunk_type == b"IDAT":
            seen_pixels = True
        if chunk_type == b"IEND":
            if length == 0 and next_offset == len(view):
                return metadata
            break
        offset = next_offset

    raise JpegConversionError("SOURCE_PNG_INVALID")


def _validate_exif(data: bytes) -> None:
    """Validate classic TIFF IFD bounds and orientation without rotating pixels."""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        raise JpegConversionError("SOURCE_PNG_INVALID")
    order = "<" if data[:2] == b"II" else ">"
    magic, first = unpack_from(order + "HI", data, 2)
    if magic != 42 or first < 8:
        raise JpegConversionError("SOURCE_PNG_INVALID")
    pending = [first]
    visited = set()
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
    while pending:
        offset = pending.pop()
        if offset in visited or len(visited) >= 64 or offset < 8 or offset + 2 > len(data):
            raise JpegConversionError("SOURCE_PNG_INVALID")
        visited.add(offset)
        count, = unpack_from(order + "H", data, offset)
        end = offset + 2 + count * 12
        if end + 4 > len(data):
            raise JpegConversionError("SOURCE_PNG_INVALID")
        tags = set()
        for entry in range(offset + 2, end, 12):
            tag, kind, length, value = unpack_from(order + "HHII", data, entry)
            if tag in tags or kind not in sizes or length == 0:
                raise JpegConversionError("SOURCE_PNG_INVALID")
            tags.add(tag)
            size = sizes[kind] * length
            if size > 4 and (value < 8 or value + size > len(data)):
                raise JpegConversionError("SOURCE_PNG_INVALID")
            if tag == 274:
                orientation, = unpack_from(order + "H", data, entry + 8)
                if kind != 3 or length != 1 or orientation != 1:
                    raise JpegConversionError("SOURCE_PNG_INVALID")
            if tag in (0x8769, 0x8825, 0xA005):
                if kind != 4 or length != 1:
                    raise JpegConversionError("SOURCE_PNG_INVALID")
                pending.append(value)
            if tag == 0x014A:  # SubIFDs need a separate support policy.
                raise JpegConversionError("SOURCE_PNG_INVALID")
        next_ifd, = unpack_from(order + "I", data, end)
        if next_ifd:
            pending.append(next_ifd)


def _validate_color_metadata(metadata: dict[bytes, bytes]) -> None:
    if b"eXIf" in metadata:
        _validate_exif(metadata[b"eXIf"])
    if b"sRGB" in metadata:
        if metadata[b"sRGB"] not in (b"\x00", b"\x01", b"\x02", b"\x03") or b"iCCP" in metadata:
            raise JpegConversionError("SOURCE_PNG_INVALID")
    if b"gAMA" in metadata and metadata[b"gAMA"] != b"\x00\x00\xb1\x8f":
        raise JpegConversionError("SOURCE_PNG_INVALID")
    if b"cHRM" in metadata:
        chroma = metadata[b"cHRM"]
        expected = (31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)
        if len(chroma) != 32 or unpack_from(">8I", chroma) != expected:
            raise JpegConversionError("SOURCE_PNG_INVALID")
    if b"iCCP" in metadata:
        # Strict allowlist of the canonical LittleCMS sRGB profile, excluding
        # only creation time and profile ID. Names alone never grant acceptance.
        payload = metadata[b"iCCP"]
        separator = payload.find(b"\x00")
        if not 1 <= separator <= 79 or payload[separator:separator + 2] != b"\x00\x00":
            raise JpegConversionError("SOURCE_PNG_INVALID")
        decoder = decompressobj()
        try:
            profile = decoder.decompress(payload[separator + 2:], 589)
        except ZlibError:
            raise JpegConversionError("SOURCE_PNG_INVALID") from None
        if len(profile) != 588 or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise JpegConversionError("SOURCE_PNG_INVALID")
        normalized = bytearray(profile)
        normalized[24:36] = bytes(12)
        normalized[84:100] = bytes(16)
        accepted_profiles = {
            "215d9fadbfc938862a82f2633b51fee128b58767f7d7ac55d32cb7e00031bb0d",  # MSFT
            "f05e871ae8d9f56127c6d4c5af6e77b7a2980e1fce8c2155188a813b71e323df",  # APPL
        }
        if sha256(normalized).hexdigest() not in accepted_profiles:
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

    metadata = _validate_png_chunks(source)
    depth, color_type = unpack_from("BB", metadata[b"IHDR"], 8)
    if depth == 16:
        # Downconversion loses low alpha/key bits. Reject before decoding.
        if color_type in (4, 6) or (color_type in (0, 2) and b"tRNS" in metadata):
            raise JpegConversionError("SOURCE_ALPHA_UNSUPPORTED")
        if color_type == 0:
            raise JpegConversionError("SOURCE_PNG_INVALID")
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
            image.load()
            _validate_color_metadata(metadata)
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
