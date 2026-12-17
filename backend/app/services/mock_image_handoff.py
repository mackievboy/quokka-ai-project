"""Opt-in file handoff for an isolated synthetic owner store."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, UUID, uuid5


class MockImageHandoff:
    def __init__(self, directory, store_id, *, until=None):
        self.directory = Path(directory)
        self.store_id = UUID(store_id)
        if until is not None and until.utcoffset() is None:
            raise ValueError("Synthetic handoff expiry requires a timezone")
        self.until = until
        info = self.directory.lstat()
        if (not self.store_id.int or not self.directory.is_absolute()
                or self.directory.resolve(strict=True) != self.directory
                or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("Expected a private synthetic handoff directory")

    def publish(self, job):
        if self.until is not None and datetime.now(timezone.utc) >= self.until:
            return
        if job.store_id != str(self.store_id) or job.state != "accepted" or job.version != 0:
            return
        job_id = str(UUID(job.id))
        prefix = "https://quokka.invalid/image-handoff/mock/" + job_id
        body = (json.dumps({
            "backend_job_id": job_id,
            "request_id": str(uuid5(NAMESPACE_URL, prefix + "/request")),
            "image_job_id": str(uuid5(NAMESPACE_URL, prefix + "/image")),
            "mock_only": True,
        }, sort_keys=True) + "\n").encode()
        target = self.directory / (job_id + ".json")
        with NamedTemporaryFile(dir=self.directory, prefix=".pending-", delete=False) as f:
            temp = Path(f.name)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        try:
            try:
                os.link(temp, target)
            except FileExistsError:
                fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as previous:
                    info = os.fstat(previous.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                            or stat.S_IMODE(info.st_mode) != 0o600
                            or previous.read(len(body)+1) != body):
                        raise ValueError("Conflicting synthetic admission") from None
            fd = os.open(self.directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temp.unlink()
