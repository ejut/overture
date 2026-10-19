"""What we remember about a file on disk, beyond its path."""

import os
from typing import NamedTuple

_MAX_SQLITE_INT = 2**63 - 1


class FileInfo(NamedTuple):
    mtime_ns: int
    size: int
    device: int | None = None
    inode: int | None = None
    added_ns: int | None = None  # creation time if the filesystem has one, else mtime


def _ident(value: int) -> int | None:
    # 0 means "not supported" on some filesystems; huge values do not fit SQLite integers.
    return value if 0 < value <= _MAX_SQLITE_INT else None


def file_info(st: os.stat_result) -> FileInfo:
    inode = _ident(st.st_ino)
    birth = getattr(st, "st_birthtime", None)
    added = int(birth * 1_000_000_000) if birth else st.st_mtime_ns
    return FileInfo(st.st_mtime_ns, st.st_size, _ident(st.st_dev) if inode else None, inode, added)
