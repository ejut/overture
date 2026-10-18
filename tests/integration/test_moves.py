import os
import shutil
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from overture.changes import engine as cs
from overture.db.repositories.tracks import IndexedRow
from overture.db.tables import Track
from overture.domain.models import TagPatch
from overture.library.fileinfo import FileInfo
from overture.library.moves import detect_moves
from overture.library.reconcile import reconcile
from overture.library.scanner import scan
from overture.tagio.registry import read_tags, write_tags
from tests.conftest import Library


def rows(engine: Engine) -> dict[str, tuple[int, str, str]]:
    """path -> (id, title, folder)"""
    with engine.connect() as conn:
        return {
            p: (i, t, f)
            for p, i, t, f in conn.execute(select(Track.path, Track.id, Track.title, Track.folder))
        }


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add("Old/1.flac", title="One", artists=["Band"])
    library.add("Old/2.mp3", title="Two", artists=["Band"])
    library.add("Other/3.flac", title="Three")
    scan(engine, [library.root])
    return library


def ids(engine: Engine) -> dict[str, int]:
    return {Path(p).name: v[0] for p, v in rows(engine).items()}


def test_renamed_file_keeps_its_row(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    (lib.root / "Old/1.flac").rename(lib.root / "Old/01 - One.flac")
    result = scan(engine, [lib.root])
    assert (result.moved, result.added, result.removed, result.updated) == (1, 0, 0, 0)
    assert ids(engine)["01 - One.flac"] == before["1.flac"]


def test_renamed_folder_keeps_all_rows_and_regroups_albums(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    (lib.root / "Old").rename(lib.root / "New")
    result = scan(engine, [lib.root])
    assert (result.moved, result.added, result.removed) == (2, 0, 0)
    now = rows(engine)
    assert {Path(p).parent.name for p in now} == {"New", "Other"}
    assert ids(engine) == before
    # no-album files are grouped by folder: album_key must follow the move
    with engine.connect() as conn:
        keys = {
            k for (k,) in conn.execute(select(Track.album_key).where(Track.folder.endswith("New")))
        }
    assert len(keys) == 1 and next(iter(keys)).endswith("New")


def test_move_between_folders(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    (lib.root / "Other").mkdir(exist_ok=True)
    (lib.root / "Old/2.mp3").rename(lib.root / "Other/2.mp3")
    assert scan(engine, [lib.root]).moved == 1
    assert ids(engine)["2.mp3"] == before["2.mp3"]


def test_renamed_and_touched_file_is_moved_and_reread(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    src = lib.root / "Old/1.flac"
    dst = lib.root / "Old/renamed.flac"
    src.rename(dst)
    os.utime(dst, ns=(2_000_000_000, 2_000_000_000))  # same inode and size, new mtime
    result = scan(engine, [lib.root])
    assert (result.moved, result.updated, result.added, result.removed) == (1, 1, 0, 0)
    assert rows(engine)[str(dst.resolve())][0] == before["1.flac"]


def test_renamed_and_rewritten_file_is_not_trusted_as_a_move(engine: Engine, lib: Library) -> None:
    """Inode alone is not proof: inodes get reused. With size and mtime both different we
    fall back to delete + add."""
    src = lib.root / "Old/1.flac"
    write_tags(src, TagPatch(path=src, set={"title": "Uno"}))  # in place: same inode
    os.utime(src, ns=(3_000_000_000, 3_000_000_000))
    src.rename(lib.root / "Old/renamed.flac")
    result = scan(engine, [lib.root])
    assert (result.moved, result.added, result.removed) == (0, 1, 1)


def test_cross_filesystem_style_move_matches_on_name_size_and_mtime(
    engine: Engine, lib: Library
) -> None:
    before = ids(engine)
    src = lib.root / "Old/1.flac"
    dst = lib.root / "Moved/1.flac"
    dst.parent.mkdir()
    shutil.copy2(src, dst)  # new inode, same name/size/mtime, like mv across devices
    src.unlink()
    result = scan(engine, [lib.root])
    assert (result.moved, result.added, result.removed) == (1, 0, 0)
    assert ids(engine)["1.flac"] == before["1.flac"]


def test_copy_without_preserved_mtime_is_a_new_track(engine: Engine, lib: Library) -> None:
    src = lib.root / "Old/1.flac"
    dst = lib.root / "Moved/1.flac"
    dst.parent.mkdir()
    shutil.copy(src, dst)
    os.utime(dst, ns=(1_000_000_000, 1_000_000_000))
    src.unlink()
    result = scan(engine, [lib.root])
    assert (result.moved, result.added, result.removed) == (0, 1, 1)


def test_ambiguous_matches_are_not_moves() -> None:
    old = {
        "/a/x.flac": IndexedRow(1, 10, 100, 1, 11),
        "/a/y.flac": IndexedRow(2, 10, 100, 1, 12),
    }
    new = {
        "/b/x.flac": FileInfo(10, 100, 2, 21),  # same name/size/mtime as both: ambiguous...
        "/c/x.flac": FileInfo(10, 100, 2, 22),
    }
    assert detect_moves(old, new) == {}
    # unique inode match
    assert detect_moves(old, {"/z.flac": FileInfo(10, 100, 1, 12)}) == {"/a/y.flac": "/z.flac"}
    # inode reused by an unrelated file: neither mtime nor size agree
    assert detect_moves(old, {"/z.flac": FileInfo(99, 555, 1, 12)}) == {}
    # hardlinks (two old rows share an inode) are ambiguous
    linked = {"/a/1": IndexedRow(1, 1, 1, 1, 5), "/a/2": IndexedRow(2, 1, 1, 1, 5)}
    assert detect_moves(linked, {"/n": FileInfo(1, 1, 1, 5)}) == {}


def test_legacy_rows_without_inodes_are_backfilled_by_the_next_scan(
    engine: Engine, lib: Library
) -> None:
    from sqlalchemy import update

    with engine.begin() as conn:
        conn.execute(update(Track).values(device=None, inode=None))
    result = scan(engine, [lib.root])
    assert result.unchanged == 3 and result.updated == 0  # nothing re-read
    with engine.connect() as conn:
        assert conn.execute(select(Track.inode).where(Track.inode.is_(None))).all() == []
    # ...so a rename is now recognised
    (lib.root / "Old/1.flac").rename(lib.root / "Old/z.flac")
    assert scan(engine, [lib.root]).moved == 1


def test_staged_changeset_follows_a_moved_file(engine: Engine, lib: Library) -> None:
    f = lib.root / "Old/1.flac"
    cs_id = cs.stage(engine, [TagPatch(path=f, set={"title": "Uno"})], [lib.root])
    moved = lib.root / "Old/renamed.flac"
    f.rename(moved)
    scan(engine, [lib.root])
    assert cs.preview(engine, cs_id)[0].path == str(moved.resolve())
    assert cs.apply(engine, cs_id).status == "applied"
    assert read_tags(moved).title == "Uno"
    # undo also follows a later move
    later = lib.root / "Old/again.flac"
    moved.rename(later)
    scan(engine, [lib.root])
    assert cs.undo(engine, cs_id).status == "undone"
    assert read_tags(later).title == "One"


def test_reconcile_detects_a_rename_from_one_event_batch(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    old, new = lib.root / "Old/1.flac", lib.root / "Old/renamed.flac"
    old.rename(new)
    out = reconcile(engine, [lib.root], [str(old.resolve()), str(new.resolve())])
    assert (out.scan.moved, out.scan.added, out.scan.removed) == (1, 0, 0)
    assert ids(engine)["renamed.flac"] == before["1.flac"]


def test_reconcile_folder_rename_of_many_files_does_not_escalate(
    engine: Engine, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from overture.library import reconcile as rec

    monkeypatch.setattr(rec, "REMOVE_LIMIT", 1)  # 2 files would have escalated as removals
    (lib.root / "Old").rename(lib.root / "New")
    out = reconcile(
        engine, [lib.root], [str((lib.root / "Old").resolve()), str((lib.root / "New").resolve())]
    )
    assert not out.needs_full_scan and out.scan.moved == 2
