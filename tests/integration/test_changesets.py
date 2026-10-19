import os
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from overture.changes import engine as cs
from overture.db.tables import Track
from overture.domain.models import TagPatch
from overture.library.scanner import scan
from overture.tagio.registry import read_tags, write_tags
from tests.conftest import Library


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add("A/1.flac", title="One", artists=["Band"], album="LP", track_number=1)
    library.add("A/2.mp3", title="Two", artists=["Band"], album="LP", track_number=2)
    scan(engine, [library.root])
    return library


def patch(path: Path, **set_: object) -> TagPatch:
    return TagPatch(path=path, set=set_)


def index_title(engine: Engine, path: Path) -> str:
    with engine.connect() as conn:
        return conn.execute(select(Track.title).where(Track.path == str(path))).scalar_one()


def stage(engine: Engine, lib: Library, *patches: TagPatch) -> int:
    return cs.stage(engine, patches, [lib.root], label="t")


def test_stage_is_index_only_and_records_preimage(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno", album="LP"))
    (item,) = cs.preview(engine, cs_id)
    assert item.patch == {"title": "Uno"}  # album unchanged: dropped
    assert item.before == {"title": "One"}
    assert read_tags(f).title == "One"  # nothing written yet
    assert cs.summary(engine, cs_id).counts == {"pending": 1}


def test_noop_patch_is_unchanged(engine: Engine, lib: Library) -> None:
    cs_id = stage(engine, lib, patch(lib.root / "A/1.flac", title="One"))
    assert cs.summary(engine, cs_id).counts == {"unchanged": 1}
    with pytest.raises(cs.StateError):
        cs.apply(engine, cs_id)


def test_stage_rejects_everything_on_any_error(
    engine: Engine, lib: Library, tmp_path: Path
) -> None:
    good = patch(lib.root / "A/1.flac", title="X")
    with pytest.raises(cs.StageError) as exc:
        stage(
            engine,
            lib,
            good,
            patch(lib.root / "A/2.mp3", bogus="x"),
            patch(tmp_path / "elsewhere.flac", title="X"),
            patch(lib.root / "A/missing.flac", title="X"),
            good,
        )
    reasons = " | ".join(e for _, e in exc.value.errors)
    assert "unknown field" in reasons
    assert "outside" in reasons
    assert "not in the library index" in reasons
    assert "more than once" in reasons
    assert cs.list_changesets(engine) == []


def test_apply_writes_files_and_refreshes_index(engine: Engine, lib: Library) -> None:
    f1, f2 = lib.root / "A/1.flac", lib.root / "A/2.mp3"
    cs_id = stage(engine, lib, patch(f1, title="Uno", genres=["Rock"]), patch(f2, title="Dos"))
    result = cs.apply(engine, cs_id)
    assert (result.done, result.conflicts, result.failed, result.status) == (2, 0, 0, "applied")
    assert read_tags(f1).title == "Uno" and read_tags(f1).genres == ["Rock"]
    assert read_tags(f2).title == "Dos"
    assert index_title(engine, f1) == "Uno"
    # the scanner sees the index as current: no rescan work
    assert scan(engine, [lib.root]).unchanged == 2


def test_undo_restores_exactly_and_clears_added_fields(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    before = read_tags(f)
    cs_id = stage(engine, lib, patch(f, title="Uno", genres=["Rock"], date="1999"))
    cs.apply(engine, cs_id)
    result = cs.undo(engine, cs_id)
    assert result.status == "undone"
    assert read_tags(f) == before
    assert index_title(engine, f) == "One"


def test_clear_field_and_undo(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = cs.stage(engine, [TagPatch(path=f, clear=["album"])], [lib.root])
    cs.apply(engine, cs_id)
    assert read_tags(f).album is None
    cs.undo(engine, cs_id)
    assert read_tags(f).album == "LP"


def test_conflict_when_file_changed_since_staging(engine: Engine, lib: Library) -> None:
    f1, f2 = lib.root / "A/1.flac", lib.root / "A/2.mp3"
    cs_id = stage(engine, lib, patch(f1, title="Uno"), patch(f2, title="Dos"))
    write_tags(f1, patch(f1, title="Someone else"))  # external edit
    result = cs.apply(engine, cs_id)
    assert (result.done, result.conflicts, result.status) == (1, 1, "partial")
    assert read_tags(f1).title == "Someone else"  # never overwritten
    (conflict,) = cs.preview(engine, cs_id, statuses=["conflict"])
    assert "title" in conflict.error


def test_unrelated_external_edit_is_not_a_conflict(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno"))
    write_tags(f, patch(f, album="Other LP"))
    assert cs.apply(engine, cs_id).status == "applied"
    assert read_tags(f).album == "Other LP"  # the other edit survives


def test_missing_file_is_a_conflict(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno"))
    f.unlink()
    result = cs.apply(engine, cs_id)
    assert result.conflicts == 1
    assert "no longer exists" in cs.preview(engine, cs_id)[0].error


def test_apply_is_resumable_after_a_crash(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno"))
    write_tags(f, patch(f, title="Uno"))  # file written, DB never updated
    result = cs.apply(engine, cs_id)
    assert (result.done, result.status) == (1, "applied")
    assert index_title(engine, f) == "Uno"


def test_conflicts_can_be_retried(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno"))
    write_tags(f, patch(f, title="Other"))
    assert cs.apply(engine, cs_id).conflicts == 1
    write_tags(f, patch(f, title="One"))  # restored by hand
    assert cs.apply(engine, cs_id).status == "applied"


def test_undo_refuses_to_clobber_later_edits(engine: Engine, lib: Library) -> None:
    f1, f2 = lib.root / "A/1.flac", lib.root / "A/2.mp3"
    cs_id = stage(engine, lib, patch(f1, title="Uno"), patch(f2, title="Dos"))
    cs.apply(engine, cs_id)
    write_tags(f1, patch(f1, title="Edited later"))
    result = cs.undo(engine, cs_id)
    assert (result.done, result.conflicts, result.status) == (1, 1, "partial")
    assert read_tags(f1).title == "Edited later"
    assert read_tags(f2).title == "Two"


def test_read_only_blocks_writes(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    cs_id = stage(engine, lib, patch(f, title="Uno"))
    with pytest.raises(cs.ReadOnlyError):
        cs.apply(engine, cs_id, read_only=True)
    assert read_tags(f).title == "One"


def test_discard_only_before_apply(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/1.flac"
    a = stage(engine, lib, patch(f, title="Uno"))
    cs.discard(engine, a)
    with pytest.raises(cs.NotFoundError):
        cs.summary(engine, a)
    b = stage(engine, lib, patch(f, title="Uno"))
    cs.apply(engine, b)
    with pytest.raises(cs.StateError):
        cs.discard(engine, b)


def test_failed_write_leaves_file_and_marks_item(engine: Engine, lib: Library) -> None:
    f = lib.root / "A/2.mp3"
    cs_id = stage(engine, lib, patch(f, title="Dos"))
    lib.root.joinpath("A").chmod(0o555)  # temp file cannot be created next to it
    try:
        if os.access(lib.root / "A", os.W_OK):
            pytest.skip("directory permissions not enforced")
        result = cs.apply(engine, cs_id)
    finally:
        lib.root.joinpath("A").chmod(0o755)
    assert (result.failed, result.status) == (1, "staged")
    assert read_tags(f).title == "Two"


def test_progress_callback(engine: Engine, lib: Library) -> None:
    cs_id = stage(
        engine, lib, patch(lib.root / "A/1.flac", title="x"), patch(lib.root / "A/2.mp3", title="y")
    )
    seen: list[tuple[int, int]] = []
    cs.apply(engine, cs_id, on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(1, 2), (2, 2)]


def test_a_corrupt_file_fails_its_item_but_not_the_whole_apply(
    engine: Engine, lib: Library
) -> None:
    f1, f2 = lib.root / "A/1.flac", lib.root / "A/2.mp3"
    cs_id = stage(engine, lib, patch(f1, title="Uno"), patch(f2, title="Dos"))
    f1.write_bytes(b"this is not a flac file at all")  # corrupted after staging
    result = cs.apply(engine, cs_id)
    assert (result.done, result.failed) == (1, 1)
    assert read_tags(f2).title == "Dos"
    (failed,) = cs.preview(engine, cs_id, statuses=["failed"])
    assert "cannot read file" in failed.error
    # a retry after repairing the file finishes the job
    f1.unlink()
    assert cs.apply(engine, cs_id).conflicts == 1  # gone now: reported as a conflict instead
