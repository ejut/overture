import os
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from overture.changes import engine as cs
from overture.changes.backup import BackupStore
from overture.db.tables import Track
from overture.domain.models import TagPatch
from overture.library.scanner import scan
from overture.ops import stage as ops
from overture.tagio.registry import read_tags
from tests.conftest import Library


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add(
        "messy/a.flac", title="First", artists=["Band"], album="LP", track_number=1, date="2001"
    )
    library.add(
        "messy/b.mp3", title="Second", artists=["Band"], album="LP", track_number=2, date="2001"
    )
    scan(engine, [library.root])
    return library


def ids(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {Path(p).name: i for i, p in conn.execute(select(Track.id, Track.path))}


def paths(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return {
            str(Path(p).relative_to(Path(p).parents[-1]))
            for (p,) in conn.execute(select(Track.path))
        }


def stage_rename(engine: Engine, lib: Library, template: str, move: bool = False) -> int:
    staged = ops.stage_operation(
        engine,
        [lib.root],
        "rename_from_tags",
        list(ids(engine).values()),
        {"template": template, "move": move},
    )
    return staged.changeset_id


def test_rename_in_place_apply_and_undo(engine: Engine, lib: Library) -> None:
    before = ids(engine)
    cs_id = stage_rename(engine, lib, "{track:02} - {title}")
    items = cs.preview(engine, cs_id)
    assert all(i.patch["path"].endswith(".flac") or i.patch["path"].endswith(".mp3") for i in items)
    assert cs.apply(engine, cs_id, roots=[lib.root]).status == "applied"
    assert sorted(p.name for p in (lib.root / "messy").iterdir()) == [
        "01 - First.flac",
        "02 - Second.mp3",
    ]
    now = ids(engine)
    assert now["01 - First.flac"] == before["a.flac"] and now["02 - Second.mp3"] == before["b.mp3"]
    assert scan(engine, [lib.root]).unchanged == 2  # the index already agrees with the disk

    assert cs.undo(engine, cs_id, roots=[lib.root]).status == "undone"
    assert sorted(p.name for p in (lib.root / "messy").iterdir()) == ["a.flac", "b.mp3"]
    assert ids(engine) == before


def test_rename_with_move_creates_folders_and_removes_emptied_ones(
    engine: Engine, lib: Library
) -> None:
    cs_id = stage_rename(engine, lib, "{artist}/{album} ({year})/{track:02} {title}", move=True)
    cs.apply(engine, cs_id, roots=[lib.root])
    assert (lib.root / "Band/LP (2001)/01 First.flac").is_file()
    assert (lib.root / "Band/LP (2001)/02 Second.mp3").is_file()
    assert not (lib.root / "messy").exists()  # emptied, so removed
    assert lib.root.is_dir()

    cs.undo(engine, cs_id, roots=[lib.root])
    assert (lib.root / "messy/a.flac").is_file() and (lib.root / "messy/b.mp3").is_file()
    assert not (lib.root / "Band").exists()


def test_folder_with_other_files_is_kept(engine: Engine, lib: Library) -> None:
    (lib.root / "messy/cover.jpg").write_bytes(b"x")
    cs_id = stage_rename(engine, lib, "{artist}/{title}", move=True)
    cs.apply(engine, cs_id, roots=[lib.root])
    assert (lib.root / "messy/cover.jpg").is_file()  # companions stay behind


def test_rename_combined_with_a_tag_edit_in_one_item(engine: Engine, lib: Library) -> None:
    f = lib.root / "messy/a.flac"
    dest = lib.root / "messy/Renamed.flac"
    cs_id = cs.stage(
        engine,
        [TagPatch(path=f, set={"title": "Changed"})],
        [lib.root],
        renames={str(f): str(dest)},
    )
    (item,) = cs.preview(engine, cs_id)
    assert set(item.patch) == {"title", "path"}
    cs.apply(engine, cs_id, roots=[lib.root])
    assert read_tags(dest).title == "Changed" and not f.exists()
    cs.undo(engine, cs_id, roots=[lib.root])
    assert read_tags(f).title == "First" and not dest.exists()


def test_apply_never_overwrites_an_existing_file(engine: Engine, lib: Library) -> None:
    cs_id = stage_rename(engine, lib, "{title}")
    other = lib.root / "messy/First.flac"
    other.write_bytes(b"a precious unrelated file")  # appears after staging
    result = cs.apply(engine, cs_id, roots=[lib.root])
    assert (result.done, result.conflicts) == (1, 1)
    assert (
        other.read_bytes() == b"a precious unrelated file" and (lib.root / "messy/a.flac").exists()
    )
    (conflict,) = cs.preview(engine, cs_id, statuses=["conflict"])
    assert "already exists" in conflict.error


def test_resuming_after_the_rename_happened_but_the_item_was_not_marked(
    engine: Engine, lib: Library
) -> None:
    cs_id = stage_rename(engine, lib, "{title}")
    src, dest = lib.root / "messy/a.flac", lib.root / "messy/First.flac"
    os.rename(src, dest)  # simulate a crash right after the rename
    result = cs.apply(engine, cs_id, roots=[lib.root])
    assert result.status == "applied" and dest.exists()
    with engine.connect() as conn:
        assert str(dest.resolve()) in {p for (p,) in conn.execute(select(Track.path))}


def test_missing_file_is_a_conflict(engine: Engine, lib: Library) -> None:
    cs_id = stage_rename(engine, lib, "{title}")
    (lib.root / "messy/a.flac").unlink()
    result = cs.apply(engine, cs_id, roots=[lib.root])
    assert result.conflicts == 1 and result.done == 1


def test_staged_edits_in_other_changesets_follow_the_rename(engine: Engine, lib: Library) -> None:
    f = lib.root / "messy/a.flac"
    other = cs.stage(engine, [TagPatch(path=f, set={"album": "Elsewhere"})], [lib.root])
    cs.apply(engine, stage_rename(engine, lib, "{title}"), roots=[lib.root])
    (item,) = cs.preview(engine, other)
    assert item.path.endswith("First.flac")
    assert cs.apply(engine, other, roots=[lib.root]).status == "applied"
    assert read_tags(lib.root / "messy/First.flac").album == "Elsewhere"


def test_stage_rejects_targets_outside_the_library(
    engine: Engine, lib: Library, tmp_path: Path
) -> None:
    f = lib.root / "messy/a.flac"
    with pytest.raises(cs.StageError, match="rejected"):
        cs.stage(engine, [], [lib.root], renames={str(f): str(tmp_path / "escape.flac")})
    with pytest.raises(cs.StageError):
        cs.stage(
            engine, [], [lib.root], renames={str(lib.root / "nope.flac"): str(lib.root / "x.flac")}
        )


def test_rename_is_backed_up_by_hard_link(engine: Engine, lib: Library, tmp_path: Path) -> None:
    f = lib.root / "messy/a.flac"
    inode = f.stat().st_ino
    backups = BackupStore(tmp_path / "bk", [lib.root])
    cs.apply(engine, stage_rename(engine, lib, "{title}"), backup=backups, roots=[lib.root])
    (copy,) = list((tmp_path / "bk").rglob("a.flac"))
    assert copy.stat().st_ino == inode
    assert (lib.root / "messy/First.flac").stat().st_ino == inode  # a rename keeps the inode too


def test_nothing_to_rename_is_reported(engine: Engine, lib: Library) -> None:
    cs.apply(engine, stage_rename(engine, lib, "{title}"), roots=[lib.root])
    with pytest.raises(ops.NothingToDoError):
        stage_rename(engine, lib, "{title}")
