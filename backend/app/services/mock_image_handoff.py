"""Opt-in synthetic file handoff for server-approved stores."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, UUID, uuid5

from app.core.config import ConfigurationError
from app.services.image_store_scopes import ImageStoreScopes


class MockImageHandoff:
    def __init__(self, directory, scopes, *, until):
        self.directory = Path(directory)
        if not isinstance(scopes, ImageStoreScopes) or until.utcoffset() is None:
            raise ValueError("Synthetic handoff expiry requires a timezone")
        self.scopes = scopes
        self.until = until
        info = self.directory.lstat()
        if (not self.directory.is_absolute()
                or self.directory.resolve(strict=True) != self.directory
                or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("Expected a private synthetic handoff directory")

    def publish(self, job, authorized_store):
        if datetime.now(timezone.utc) >= self.until:
            return
        scope = self.scopes.for_store(authorized_store)
        if scope is None or job.state != "accepted" or job.version != 0:
            return
        if job.store_id != str(authorized_store):
            raise ValueError("Committed job store does not match authorized store")
        job_id = str(UUID(job.id))
        prefix = "https://quokka.invalid/image-handoff/mock/" + job_id
        body = (json.dumps({
            "backend_job_id": job_id,
            "store_id": str(authorized_store),
            "image_scope": scope,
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


def load_mock_image_handoff(environ):
    directory = environ.get("QUOKKA_IMAGE_MOCK_ADMISSIONS_DIR")
    routes = environ.get("QUOKKA_IMAGE_MOCK_ROUTES_FILE")
    until = environ.get("QUOKKA_IMAGE_MOCK_UNTIL")
    if all(value is None for value in (directory, routes, until)):
        return None
    try:
        if not (directory and routes and until):
            raise ValueError()
        return MockImageHandoff(directory, ImageStoreScopes.from_file(routes),
                                until=datetime.fromisoformat(until))
    except (OSError, TypeError, ValueError):
        raise ConfigurationError("Synthetic Image handoff requires a private queue, scope map and expiry.") from None
