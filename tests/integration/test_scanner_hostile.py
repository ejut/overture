"""A library is full of surprises; none of them may stop a scan."""

import os
import shutil
import stat
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select

from overture.db.tables import Track
from overture.library.scanner import scan, walk_audio
from tests.conftest import FIXTURES, Library


def count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(select(func.count()).select_from(Track)).scalar_one())


def test_odd_files_are_reported_and_good_ones_still_indexed(
    engine: Engine, library: Library
) -> None:
    library.add("good.flac", title="Good")
    root = library.root
    (root / "empty.mp3").write_bytes(b"")  # zero bytes
    (root / "wrong.flac").write_bytes((FIXTURES / "silent.mp3").read_bytes())  # mp3 data, flac name
    (root / "random.m4a").write_bytes(os.urandom(2048))
    (root / "dir.flac").mkdir()  # a directory with an audio extension
    shutil.copy(FIXTURES / "silent.mp3", root / "dir.flac" / "inside.mp3")
    os.symlink(root / "nowhere.flac", root / "broken-link.flac")  # dangling symlink
    result = scan(engine, [root])
    assert result.added == 2 and count(engine) == 2  # good.flac and the file inside dir.flac/
    bad = {Path(p).name for p, _ in result.errors}
    assert {"empty.mp3", "wrong.flac", "random.m4a"} <= bad
    assert dict((Path(p).name, e) for p, e in result.errors)["empty.mp3"] == "empty file"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_unreadable_files_and_folders_do_not_stop_the_scan(
    engine: Engine, library: Library
) -> None:
    library.add("ok/1.flac", title="One")
    secret = library.add("locked/2.flac", title="Two")
    secret.chmod(0)
    secret.parent.chmod(stat.S_IRUSR | stat.S_IXUSR)
    blocked = library.root / "blocked"
    blocked.mkdir()
    library.add("blocked/3.flac", title="Three")
    blocked.chmod(0)
    try:
        result = scan(engine, [library.root])
        assert count(engine) == 1
        assert any("locked" in p or "blocked" in p for p, _ in result.errors)
    finally:
        blocked.chmod(0o755)
        secret.chmod(0o644)
        secret.parent.chmod(0o755)


def test_rows_under_an_unreadable_folder_are_kept(engine: Engine, library: Library) -> None:
    if os.geteuid() == 0:
        pytest.skip("root ignores file permissions")
    library.add("keep/1.flac", title="One")
    library.add("other/2.flac", title="Two")
    scan(engine, [library.root])
    keep = library.root / "keep"
    keep.chmod(0)
    try:
        result = scan(engine, [library.root])
        assert result.removed == 0 and count(engine) == 2  # not deleted just because unreadable
    finally:
        keep.chmod(0o755)


def test_file_names_that_are_not_valid_utf8_are_skipped_not_fatal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux allows arbitrary bytes in names; SQLite and JSON do not. Such files are reported."""
    bad = "bad\udcff.flac"  # what os.fsdecode gives for the byte 0xff

    class Entry:
        def __init__(self, name: str, directory: bool = False) -> None:
            self.name, self.path, self._dir = name, str(tmp_path / name), directory

        def is_dir(self) -> bool:
            return self._dir

        def stat(self) -> os.stat_result:
            return os.stat(tmp_path)

    class FakeScandir:
        def __enter__(self) -> list[Entry]:
            return [Entry(bad), Entry("fine.flac")]

        def __exit__(self, *a: object) -> None:
            return None

    real_scandir = os.scandir
    monkeypatch.setattr(
        os, "scandir", lambda p: FakeScandir() if str(p) == str(tmp_path) else real_scandir(p)
    )
    errors: list[tuple[str, str]] = []
    found = [Path(p).name for p, _ in walk_audio(tmp_path, errors)]
    assert found == ["fine.flac"] and "UTF-8" in errors[0][1]
