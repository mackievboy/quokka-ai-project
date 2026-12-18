"""Read DSNs from owner-private or root/group read-only POSIX files."""
import os
from pathlib import Path
import stat

from app.core.config import ConfigurationError


def _allowed(info, uid, groups):
    mode = stat.S_IMODE(info.st_mode)
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and 0 < info.st_size <= 8192
            and ((info.st_uid == uid and mode in (0o400, 0o600))
                 or (info.st_uid == 0 and info.st_gid in groups and mode == 0o440)))


def read_dsn_file(path):
    """No environment prefix, symlinks, hard links, broad permissions or value errors."""
    try:
        file = Path(path)
        if (not file.is_absolute() or file.resolve(strict=True) != file
                or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'getuid')):
            raise ValueError()
        uid = os.getuid()
        groups = set(os.getgroups()) | {os.getgid()}
        parent = file.parent.stat()
        if parent.st_mode & 0o022 or parent.st_uid not in (0, uid):
            raise ValueError()
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            if not _allowed(os.fstat(stream.fileno()), uid, groups):
                raise ValueError()
            raw = stream.read(8193)
        value = raw.decode('utf-8').removesuffix('\n').removesuffix('\r')
        if (len(raw) > 8192 or not value.startswith(('postgresql://', 'postgres://'))
                or any(char.isspace() or ord(char) < 32 for char in value)):
            raise ValueError()
        return value
    except Exception:
        raise ConfigurationError('A restricted single-line PostgreSQL DSN file is required.') from None
