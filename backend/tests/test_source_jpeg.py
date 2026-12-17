"""Original JPEG bytes, actual producer validation and fail-closed boundaries."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import hashlib
from importlib.util import find_spec
from io import BytesIO
import unittest
import threading
from unittest.mock import patch

from app.services.source_jpeg import (SourceJPEGDecoder, SourceJPEGError,
                                     SourceJPEGLimits, inspect_source_jpeg)


LIMITS = SourceJPEGLimits(10 * 1024 * 1024, 4096, 4096, 4096 * 4096)
AVAILABLE = all(find_spec(name) is not None for name in ('PIL', 'quokka_image_validation'))


def jpeg(*, size=(4, 3), mode='RGB', exif=False, progressive=False):
    from PIL import Image
    stream = BytesIO()
    options = dict(progressive=progressive)
    if exif:
        data = Image.Exif()
        data[274] = 6  # Orientation changes presentation, never the original bytes.
        data[270] = 'private-original-metadata'
        options['exif'] = data
    Image.new(mode, size).save(stream, format='JPEG', **options)
    return stream.getvalue()


class LimitsTests(unittest.TestCase):
    def test_limits_require_explicit_bounded_integers(self):
        for name in ('max_bytes', 'max_width', 'max_height', 'max_pixels'):
            for value in (True, 0, -1, 1.5, '4096', None, 100_000_001):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    replace(LIMITS, **{name: value})

    def test_type_empty_mime_and_size_fail_before_decoder(self):
        for body, mime, limits, code in (
                (b'', 'image/jpeg', LIMITS, 'INVALID_SOURCE_JPEG'),
                (bytearray(b'x'), 'image/jpeg', LIMITS, 'INVALID_SOURCE_JPEG'),
                ('private-original', 'image/jpeg', LIMITS, 'INVALID_SOURCE_JPEG'),
                (b'x', 'image/png', LIMITS, 'INVALID_SOURCE_JPEG'),
                (b'xx', 'image/jpeg', replace(LIMITS, max_bytes=1), 'SOURCE_JPEG_TOO_LARGE')):
            with self.subTest(code=code), patch('app.services.source_jpeg._decoder') as decoder:
                with self.assertRaises(SourceJPEGError) as raised:
                    inspect_source_jpeg(body, content_type=mime, limits=limits)
                self.assertEqual(raised.exception.code, code)
                decoder.assert_not_called()
                self.assertNotIn('private-original', str(raised.exception))


@unittest.skipUnless(AVAILABLE, 'Approved Image validator and Pillow installation required.')
class JPEGTests(unittest.TestCase):
    def test_preserves_original_exif_bytes_digest_and_encoded_geometry(self):
        body = jpeg(exif=True)
        result = inspect_source_jpeg(body, content_type='image/jpeg', limits=LIMITS)
        self.assertIs(result.body, body)
        self.assertEqual((result.width, result.height), (4, 3))
        self.assertEqual(result.sha256, hashlib.sha256(body).hexdigest())
        self.assertEqual(result.byte_length, len(body))
        self.assertEqual(result.content_type, 'image/jpeg')
        self.assertNotIn('private-original', repr(result))
        with self.assertRaises(FrozenInstanceError):
            result.width = 99

    def test_actual_jpeg_modes_and_progressive_decode_without_conversion(self):
        for options in (dict(mode='L'), dict(mode='CMYK'), dict(progressive=True)):
            with self.subTest(options=options):
                body = jpeg(**options)
                self.assertEqual(inspect_source_jpeg(body, content_type='image/jpeg', limits=LIMITS).body, body)

    def test_exact_byte_and_geometry_boundaries(self):
        body = jpeg()
        exact = SourceJPEGLimits(len(body), 4, 3, 12)
        self.assertEqual(inspect_source_jpeg(body, content_type='image/jpeg', limits=exact).width, 4)
        for limits in (replace(exact, max_width=3), replace(exact, max_height=2),
                       replace(exact, max_pixels=11)):
            with self.subTest(limits=limits), self.assertRaises(SourceJPEGError) as raised:
                inspect_source_jpeg(body, content_type='image/jpeg', limits=limits)
            self.assertEqual(raised.exception.code, 'INVALID_SOURCE_JPEG')

    def test_disguised_png_fake_magic_and_truncated_jpeg_are_rejected(self):
        from PIL import Image
        stream = BytesIO()
        Image.new('RGB', (4, 3)).save(stream, format='PNG')
        for body in (stream.getvalue(), b'\xff\xd8\xffprivate-original', jpeg()[:-20]):
            with self.subTest(size=len(body)), self.assertRaises(SourceJPEGError) as raised:
                inspect_source_jpeg(body, content_type='image/jpeg', limits=LIMITS)
            self.assertEqual(raised.exception.code, 'INVALID_SOURCE_JPEG')
            self.assertNotIn('private-original', str(raised.exception))

    def test_geometry_is_checked_before_full_decoder_load(self):
        from quokka_image_validation import verify_bytes
        with patch('quokka_image_validation.verify_bytes', wraps=verify_bytes) as decode:
            with self.assertRaises(SourceJPEGError):
                inspect_source_jpeg(jpeg(size=(5, 3)), content_type='image/jpeg',
                                    limits=replace(LIMITS, max_width=4))
            decode.assert_not_called()

    def test_global_truncation_override_is_not_silently_used_or_modified(self):
        from PIL import ImageFile
        with patch.object(ImageFile, 'LOAD_TRUNCATED_IMAGES', True):
            with self.assertRaises(SourceJPEGError) as raised:
                inspect_source_jpeg(jpeg(), content_type='image/jpeg', limits=LIMITS)
            self.assertEqual(raised.exception.code, 'SOURCE_JPEG_DECODER_UNAVAILABLE')
            self.assertTrue(ImageFile.LOAD_TRUNCATED_IMAGES)

    def test_missing_or_changed_package_version_fails_closed(self):
        for error in (ValueError('private-original'), ImportError('private-original')):
            with patch('app.services.source_jpeg.version', side_effect=error):
                with self.assertRaises(SourceJPEGError) as raised:
                    inspect_source_jpeg(jpeg(), content_type='image/jpeg', limits=LIMITS)
                self.assertEqual(raised.exception.code, 'SOURCE_JPEG_DECODER_UNAVAILABLE')
                self.assertNotIn('private-original', str(raised.exception))
        with patch('app.services.source_jpeg.version', return_value='0.0.0'):
            with self.assertRaises(SourceJPEGError) as raised:
                inspect_source_jpeg(jpeg(), content_type='image/jpeg', limits=LIMITS)
            self.assertEqual(raised.exception.code, 'SOURCE_JPEG_DECODER_UNAVAILABLE')


@unittest.skipUnless(AVAILABLE, 'Approved Image validator and Pillow installation required.')
class AsyncDecoderTests(unittest.IsolatedAsyncioTestCase):
    async def test_runs_off_event_loop_and_rejects_work_when_capacity_is_full(self):
        body = jpeg()
        expected = inspect_source_jpeg(body, content_type='image/jpeg', limits=LIMITS)
        entered, finish = threading.Event(), threading.Event()
        caller_thread = threading.get_ident()
        worker_threads = []

        def slow(*args, **kwargs):
            worker_threads.append(threading.get_ident())
            entered.set()
            if not finish.wait(3):
                raise RuntimeError('Synthetic decoder wait exceeded.')
            return expected

        decoder = SourceJPEGDecoder(LIMITS, concurrency=1)
        with patch('app.services.source_jpeg.inspect_source_jpeg', side_effect=slow) as decode:
            task = asyncio.create_task(decoder.inspect(body, content_type='image/jpeg'))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                with self.assertRaises(SourceJPEGError) as raised:
                    await decoder.inspect(body, content_type='image/jpeg')
                self.assertEqual(raised.exception.code, 'SOURCE_JPEG_BUSY')
                self.assertNotEqual(worker_threads, [caller_thread])
                self.assertEqual(decode.call_count, 1)
            finally:
                finish.set()
                self.assertEqual(await task, expected)
                await decoder.aclose()

    async def test_cancellation_does_not_release_capacity_while_thread_is_running(self):
        body = jpeg()
        entered, finish = threading.Event(), threading.Event()
        expected = inspect_source_jpeg(body, content_type='image/jpeg', limits=LIMITS)

        def slow(*args, **kwargs):
            entered.set()
            if not finish.wait(3):
                raise RuntimeError('Synthetic decoder wait exceeded.')
            return expected

        decoder = SourceJPEGDecoder(LIMITS, concurrency=1)
        with patch('app.services.source_jpeg.inspect_source_jpeg', side_effect=slow) as decode:
            task = asyncio.create_task(decoder.inspect(body, content_type='image/jpeg'))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                with self.assertRaises(SourceJPEGError) as raised:
                    await decoder.inspect(body, content_type='image/jpeg')
                self.assertEqual(raised.exception.code, 'SOURCE_JPEG_BUSY')
                self.assertEqual(decode.call_count, 1)
            finally:
                finish.set()
                await decoder.aclose()

    async def test_capacity_returns_after_failed_decode_and_shutdown_rejects_new_work(self):
        decoder = SourceJPEGDecoder(LIMITS, concurrency=1)
        with self.assertRaises(SourceJPEGError):
            await decoder.inspect(b'not-jpeg', content_type='image/jpeg')
        body = jpeg()
        self.assertEqual((await decoder.inspect(body, content_type='image/jpeg')).body, body)
        await decoder.aclose()
        await decoder.aclose()
        with self.assertRaises(SourceJPEGError) as raised:
            await decoder.inspect(body, content_type='image/jpeg')
        self.assertEqual(raised.exception.code, 'SOURCE_JPEG_DECODER_UNAVAILABLE')

    async def test_invalid_input_never_starts_a_thread(self):
        decoder = SourceJPEGDecoder(LIMITS, concurrency=1)
        with patch('app.services.source_jpeg.asyncio.to_thread') as work:
            with self.assertRaises(SourceJPEGError):
                await decoder.inspect(b'x', content_type='image/png')
            work.assert_not_called()
        await decoder.aclose()

    async def test_capacity_requires_explicit_bounded_integer(self):
        for value in (None, True, 0, 5, 1.5, '1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                SourceJPEGDecoder(LIMITS, concurrency=value)
