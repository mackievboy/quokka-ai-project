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
