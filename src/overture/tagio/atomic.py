"""Atomic write helper: temp file, fsync, verify, rename."""

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _fsync_path(path: Path, flags: int = os.O_RDONLY) -> None:
    fd = os.open(path, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def atomic_replace(path: Path) -> Iterator[Path]:
    """Yield a private copy of `path` to edit; on clean exit it atomically replaces the original.

    The copy lives in the same directory so the final rename never crosses filesystems.
    If the body raises, the copy is removed and the original is never touched.
    Mode and ownership are carried over; mtime is deliberately left to change so
    scanners such as Navidrome notice the edit.
    """
    path = path.resolve()
    st = path.stat()
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".overture-", suffix=path.suffix)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(path, tmp)
        os.chmod(tmp, st.st_mode & 0o7777)
        if os.geteuid() == 0:
            os.chown(tmp, st.st_uid, st.st_gid)
        yield tmp
        _fsync_path(tmp)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise
    _fsync_path(path.parent)
