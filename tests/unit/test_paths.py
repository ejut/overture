from pathlib import Path

import pytest

from overture.security.paths import PathOutsideRootError, resolve_in_roots


def test_inside_root(tmp_path: Path) -> None:
    f = tmp_path / "a" / "b.flac"
    assert resolve_in_roots(f, [tmp_path]) == f.resolve()


def test_traversal_rejected(tmp_path: Path) -> None:
    with pytest.raises(PathOutsideRootError):
        resolve_in_roots(tmp_path / ".." / "etc" / "passwd", [tmp_path])
