import os
from pathlib import Path

import pytest

from overture.tagio.atomic import atomic_replace


def test_replaces_on_success(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"old")
    f.chmod(0o640)
    with atomic_replace(f) as tmp:
        assert tmp.parent == f.parent and tmp != f
        tmp.write_bytes(b"new")
    assert f.read_bytes() == b"new"
    assert f.stat().st_mode & 0o777 == 0o640
    assert os.listdir(tmp_path) == ["a.bin"]


def test_original_untouched_on_error(tmp_path: Path) -> None:
    f = tmp_path / "a.bin"
    f.write_bytes(b"old")
    with pytest.raises(RuntimeError), atomic_replace(f) as tmp:
        tmp.write_bytes(b"half-written")
        raise RuntimeError("boom")
    assert f.read_bytes() == b"old"
    assert os.listdir(tmp_path) == ["a.bin"]
