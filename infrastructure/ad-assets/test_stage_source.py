import hashlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from PIL import Image

from stage_source import MAX_BYTES, stage


def photo(fmt="JPEG", size=(32, 16), color="green"):
    stream = BytesIO()
    Image.new("RGB", size, color).save(stream, format=fmt)
    return stream.getvalue()


class StageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store, self.asset = uuid4(), uuid4()
        self.bundle = self.root / str(self.store) / str(self.asset)

    def upload(self, body):
        return stage(self.root, BytesIO(body), self.store, self.asset, (64, 64, 1024))

    def test_jpeg_bundle_matches_worker_metadata(self):
        body = photo()
        self.assertEqual(self.upload(body), "staged")
        self.assertEqual((self.bundle / "original").read_bytes(), body)
        meta = self.bundle / "photo_asset.json"
        self.assertEqual(json.loads(meta.read_bytes()), {
            "id": str(self.asset), "store_id": str(self.store), "content_type": "image/jpeg",
            "sha256": hashlib.sha256(body).hexdigest(), "byte_length": len(body),
            "width": 32, "height": 16,
        })
        self.assertEqual(stat.S_IMODE(meta.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.bundle.stat().st_mode), 0o700)

    def test_png_replay_and_conflict(self):
        body = photo("PNG")
        self.assertEqual(self.upload(body), "staged")
        self.assertEqual(self.upload(body), "already_staged")
        with self.assertRaisesRegex(ValueError, "Source asset conflict"):
            self.upload(photo("PNG", color="pink"))
        self.assertEqual((self.bundle / "original").read_bytes(), body)

    def test_concurrent_uploads_publish_once(self):
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(self.upload, [photo()] * 2))
        self.assertCountEqual(outcomes, ["staged", "already_staged"])

    def test_invalid_inputs_do_not_publish(self):
        image = Image.new("RGB", (4, 4), "red")
        frames = BytesIO()
        image.save(frames, format="PNG", save_all=True, append_images=[Image.new("RGB", (4, 4), "blue")])
        for payload in (b"", bytes(MAX_BYTES + 1), b"invalid", photo()[:-10], photo("GIF"),
                        photo(size=(33, 33)), photo(size=(65, 1)), frames.getvalue()):
            with self.subTest(length=len(payload)):
                with self.assertRaises((ValueError, OSError, SyntaxError)):
                    self.upload(payload)
                self.assertFalse(self.bundle.exists())

    def test_existing_symlink_is_rejected(self):
        self.bundle.parent.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.upload(photo())
        self.assertFalse((self.root / str(self.asset)).exists())


if __name__ == "__main__":
    unittest.main()
