"""Stage one Backend-authorized source photo in a private VM directory."""

import argparse
import hashlib
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from PIL import Image, ImageFile
from quokka_image_validation import verify_bytes


MAX_BYTES = 10 * 1024 * 1024
CONTENT_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png"}


def inspect_photo(stream, store, asset, max_width, max_height, max_pixels):
    if (version("Pillow") != "11.1.0" or version("quokka-image-validation") != "0.1.0rc1"
            or ImageFile.LOAD_TRUNCATED_IMAGES):
        raise ValueError("Image validation dependency mismatch")
    body = stream.read(MAX_BYTES + 1)
    if not 0 < len(body) <= MAX_BYTES:
        raise ValueError("Invalid photo length")
    with Image.open(BytesIO(body), formats=list(CONTENT_TYPES)) as image:
        width, height = image.size
        if (not 0 < width <= max_width or not 0 < height <= max_height
                or width * height > max_pixels or getattr(image, "n_frames", 1) != 1):
            raise ValueError("Invalid photo dimensions or frame count")
        content_type = CONTENT_TYPES[image.format]
        image.verify()
    metadata = {
        "store_id": str(store), "id": str(asset), "content_type": content_type,
        "byte_length": len(body), "sha256": hashlib.sha256(body).hexdigest(),
        "width": width, "height": height,
    }
    verify_bytes(metadata, body, content_type=content_type, content_length=len(body))
    return metadata, body


def private_dir(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("Invalid staging directory")


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_private(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > limit):
            raise ValueError("Invalid staged file")
        return f.read(limit + 1)


def stage(root, stream, store, asset, limits):
    if (not root.is_absolute() or root.resolve(strict=True) != root
            or not isinstance(store, UUID) or not store.int
            or not isinstance(asset, UUID) or not asset.int
            or any(type(n) is not int or n <= 0 for n in limits)
            or limits[0] > 16384 or limits[1] > 16384 or limits[2] > 50_000_000):
        raise ValueError("Invalid staging parameters")
    private_dir(root)
    metadata, original = inspect_photo(stream, store, asset, *limits)
    parent = root / str(store)
    parent.mkdir(mode=0o700, exist_ok=True)
    private_dir(parent)
    sync_dir(root)
    destination = parent / str(asset)
    encoded = (json.dumps(metadata, sort_keys=True) + "\n").encode()
    with TemporaryDirectory(prefix=".upload-", dir=parent) as temp:
        # A completed bundle always contains both files, published by one rename.
        bundle = Path(temp) / "bundle"
        bundle.mkdir(mode=0o700)
        for name, body in (("original", original), ("photo_asset.json", encoded)):
            fd = os.open(bundle / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
        sync_dir(bundle)
        try:
            bundle.rename(destination)
        except OSError:
            # A concurrent upload may already have published a complete bundle.
            # Never accept a different original under the same asset ID.
            private_dir(destination)
            if (read_private(destination / "photo_asset.json", 4096) != encoded
                    or read_private(destination / "original", MAX_BYTES) != original):
                raise ValueError("Source asset conflict") from None
            sync_dir(parent)
            return "already_staged"
        sync_dir(parent)
    return "staged"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/assets"))
    parser.add_argument("--store", required=True, type=UUID)
    parser.add_argument("--asset", required=True, type=UUID)
    parser.add_argument("--max-width", required=True, type=int)
    parser.add_argument("--max-height", required=True, type=int)
    parser.add_argument("--max-pixels", required=True, type=int)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        outcome = stage(args.root, sys.stdin.buffer, args.store, args.asset,
                        (args.max_width, args.max_height, args.max_pixels))
    except Exception:
        print("source staging rejected", file=sys.stderr)
        return 1
    print(outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
