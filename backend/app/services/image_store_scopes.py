"""Server-owned store to Image scope mapping shared by admission and permit verification."""

import json
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType
from uuid import UUID


MAX_CONFIG_BYTES = 16 * 1024
SCOPE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate Image routing key")
    return result


class ImageStoreScopes:
    def __init__(self, routes):
        if type(routes) is not dict or not 1 <= len(routes) <= 128:
            raise ValueError("An explicit Image scope map is required")
        verified = {}
        for store, scope in routes.items():
            if type(store) is not str or type(scope) is not str:
                raise ValueError("Invalid Image scope mapping")
            store_id = UUID(store)
            if not store_id.int or str(store_id) != store or not SCOPE_PATTERN.fullmatch(scope):
                raise ValueError("Invalid Image scope mapping")
            verified[store_id] = scope
        if len(set(verified.values())) != len(verified):
            raise ValueError("An Image scope must identify one store")
        self._routes = MappingProxyType(verified)

    @classmethod
    def from_file(cls, file_path):
        path = Path(file_path)
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise ValueError("Expected an absolute Image scope configuration path")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid())
                    or info.st_mode & 0o022 or not 0 < info.st_size <= MAX_CONFIG_BYTES):
                raise ValueError("Invalid Image scope configuration permissions or size")
            body = f.read(MAX_CONFIG_BYTES + 1)
            if len(body) != info.st_size:
                raise ValueError("Image scope configuration changed while reading")
        return cls(json.loads(body, object_pairs_hook=_unique_object))

    def for_store(self, store_id):
        if not isinstance(store_id, UUID):
            raise ValueError("A verified store UUID is required")
        return self._routes.get(store_id)
