"""Synthetic PNG fixtures for the opt-in Instagram JPEG converter."""
from hashlib import sha256
from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from app.publishing.checks import check_image
from app.publishing.sns_jpeg import JpegConversionError, convert_sns_png


def image_bytes(size=(80, 100), *, mode="RGB", color="orange", image_format="PNG"):
    with Image.new(mode, size, color) as image:
        output = BytesIO()
        if image_format == "PNG":
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("Comment", "synthetic input metadata")
            image.save(output, image_format, pnginfo=metadata)
        else:
            image.save(output, image_format)
        return output.getvalue()


def convert(source):
    return convert_sns_png(source, expected_png_sha256=sha256(source).hexdigest())


class SnsJpegTests(unittest.TestCase):
    def test_preserves_dimensions_and_returns_both_digests(self):
        source = image_bytes()
        result = convert(source)
        self.assertEqual(result.source_png_sha256, sha256(source).hexdigest())
        self.assertEqual(result.jpeg_sha256, sha256(result.body).hexdigest())
        self.assertEqual((result.width, result.height), (80, 100))
        self.assertFalse(check_image(result.body))
        with Image.open(BytesIO(result.body)) as image:
            image.load()
            self.assertEqual((image.format, image.size), ("JPEG", (80, 100)))
            self.assertNotIn("comment", image.info)
            self.assertNotIn("exif", image.info)

    def test_rejects_wrong_hash_before_decoding(self):
        with patch("PIL.Image.open") as decoder:
            with self.assertRaisesRegex(JpegConversionError, "SOURCE_HASH_MISMATCH"):
                convert_sns_png(image_bytes(), expected_png_sha256="a" * 64)
            decoder.assert_not_called()

    def test_rejects_invalid_or_wrong_format(self):
        for source in (b"not an image", image_bytes(image_format="JPEG"), image_bytes()[:50]):
            with self.subTest(size=len(source)):
                with self.assertRaisesRegex(JpegConversionError, "SOURCE_PNG_INVALID"):
                    convert(source)

    def test_ratio_boundaries_without_resizing(self):
        for size in ((80, 100), (100, 100), (191, 100)):
            with self.subTest(size=size):
                result = convert(image_bytes(size))
                self.assertEqual((result.width, result.height), size)
                self.assertFalse(check_image(result.body))
        for size in ((79, 100), (192, 100)):
            with self.subTest(size=size):
                with self.assertRaisesRegex(JpegConversionError, "PUBLISH_IMAGE_UNSUPPORTED"):
                    convert(image_bytes(size))

    def test_output_byte_limit(self):
        source = image_bytes()
        length = len(convert(source).body)
        with patch("app.publishing.checks.IMAGE_MAX_BYTES", length):
            self.assertEqual(len(convert(source).body), length)
        with patch("app.publishing.checks.IMAGE_MAX_BYTES", length - 1):
            with self.assertRaisesRegex(JpegConversionError, "PUBLISH_IMAGE_UNSUPPORTED"):
                convert(source)

    def test_rejects_transparent_source(self):
        with self.assertRaisesRegex(JpegConversionError, "SOURCE_ALPHA_UNSUPPORTED"):
            convert(image_bytes(mode="RGBA", color=(0, 0, 0, 128)))
        self.assertFalse(check_image(convert(image_bytes(mode="RGBA", color=(0, 0, 0, 255))).body))

    def test_rejects_overlarge_source_before_decoding_pixels(self):
        source = image_bytes()
        with patch("app.publishing.sns_jpeg.MAX_SOURCE_PIXELS", 7_999):
            with self.assertRaisesRegex(JpegConversionError, "SOURCE_TOO_LARGE"):
                convert(source)
        with patch("app.publishing.sns_jpeg.MAX_SOURCE_BYTES", len(source) - 1):
            with self.assertRaisesRegex(JpegConversionError, "SOURCE_TOO_LARGE"):
                convert(source)

    def test_rejects_oversized_dimension_before_padding(self):
        source = image_bytes((80, 100))
        with patch("app.publishing.sns_jpeg.MAX_SOURCE_DIMENSION", 99):
            with self.assertRaisesRegex(JpegConversionError, "SOURCE_TOO_LARGE"):
                convert(source)

# Metadata fixtures are generated locally from synthetic pixels.
def metadata_png(*chunks):
    from struct import pack
    from zlib import crc32
    source = image_bytes()
    encoded = b""
    for kind, payload in chunks:
        encoded += pack(">I", len(payload)) + kind + payload + pack(">I", crc32(kind + payload))
    return source[:33] + encoded + source[33:]


def exif_orientation(value=1, kind=3, count=1):
    from struct import pack
    return b"II" + pack("<HIH", 42, 8, 1) + pack("<HHI", 274, kind, count) + pack("<I", value) + pack("<I", 0)


def test_allowed_color_metadata_preserves_dimensions():
    from struct import pack
    from zlib import compress
    from PIL import ImageCms
    chroma = pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    cases = [
        (),
        ((b"eXIf", exif_orientation()),),
        ((b"sRGB", b"\x00"),),
        ((b"gAMA", pack(">I", 45455)),),
        ((b"cHRM", chroma),),
        ((b"sRGB", b"\x03"), (b"gAMA", pack(">I", 45455)), (b"cHRM", chroma)),
        ((b"iCCP", b"known-profile\x00\x00" + compress(profile)),),
    ]
    for chunks in cases:
        result = convert(metadata_png(*chunks))
        assert (result.width, result.height) == (80, 100)
        assert not check_image(result.body)


def test_rejects_orientation_2_through_8_and_malformed_exif():
    cases = [exif_orientation(i) for i in range(2, 9)]
    cases += [b"broken", exif_orientation(1, kind=4), exif_orientation(9),
              exif_orientation(1, count=2), exif_orientation()[:-2]]
    for exif in cases:
        with unittest.TestCase().assertRaisesRegex(JpegConversionError, "SOURCE_PNG_INVALID"):
            convert(metadata_png((b"eXIf", exif)))


def test_rejects_unsupported_damaged_and_conflicting_color_metadata():
    from struct import pack
    from zlib import compress
    from PIL import ImageCms
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    changed = bytearray(profile)
    changed[-1] ^= 1  # Preserve an sRGB name while changing its actual color data.
    icc = b"sRGB\x00\x00" + compress(profile)
    cases = [
        ((b"gAMA", pack(">I", 100000)),),
        ((b"gAMA", b"bad"),),
        ((b"cHRM", pack(">8I", *([1] * 8))),),
        ((b"sRGB", b"\x04"),),
        ((b"sRGB", b""),),
        ((b"sRGB", b"\x00"), (b"gAMA", pack(">I", 100000))),
        ((b"sRGB", b"\x00"), (b"iCCP", icc)),
        ((b"sRGB", b"\x00"), (b"sRGB", b"\x00")),
        ((b"iCCP", b"sRGB\x00\x00" + compress(bytes(changed))),),
        ((b"iCCP", b"sRGB\x00\x00" + compress(b"broken")),),
        ((b"iCCP", b"sRGB\x00\x00not-zlib"),),
        ((b"iCCP", icc + b"trailing"),),
        ((b"cICP", b"\x09\x10\x00\x01"),),
    ]
    for chunks in cases:
        with unittest.TestCase().assertRaisesRegex(JpegConversionError, "SOURCE_PNG_INVALID"):
            convert(metadata_png(*chunks))


def high_bit_png(color_type, *, transparent=False, duplicate_header=False):
    from struct import pack
    from zlib import crc32, compress

    def chunk(kind, payload):
        return pack(">I", len(payload)) + kind + payload + pack(">I", crc32(kind + payload))

    if color_type == 0:
        row = pack(">H", 16384) * 40 + pack(">H", 49152) * 40
        key = pack(">H", 16384)
    elif color_type == 2:
        key = pack(">3H", 0x1234, 0x5678, 0x99AB)
        row = key * 80
    else:
        key = b""
        row = pack(">4H", 65535, 65535, 65535, 65534) * 80
    header = chunk(b"IHDR", pack(">IIBBBBB", 80, 100, 16, color_type, 0, 0, 0))
    if duplicate_header:
        header = chunk(b"IHDR", pack(">IIBBBBB", 80, 100, 8, 2, 0, 0, 0)) + header
    metadata = chunk(b"tRNS", key) if transparent else b""
    return (b"\x89PNG\r\n\x1a\n" + header + metadata
            + chunk(b"IDAT", compress((b"\x00" + row) * 100)) + chunk(b"IEND", b""))
