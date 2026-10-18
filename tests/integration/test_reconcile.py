import shutil
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from overture.db.tables import Track
from overture.library import reconcile as rec
from overture.library.reconcile import reconcile
from overture.library.scanner import ScanError, scan
from tests.conftest import Library


def paths_in_index(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return {p for (p,) in conn.execute(select(Track.path))}


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add("A/1.flac", title="One")
    library.add("A/2.mp3", title="Two")
    library.add("B/3.flac", title="Three")
    scan(engine, [library.root])
    return library


def run(engine: Engine, lib: Library, *paths: Path):  # type: ignore[no-untyped-def]
    return reconcile(engine, [lib.root], [str(p.parent.resolve() / p.name) for p in paths])


def test_new_file_is_added_and_only_it_is_read(engine: Engine, lib: Library) -> None:
    new = lib.add("A/4.flac", title="Four")
    out = run(engine, lib, new)
    assert (out.scan.added, out.scan.updated, out.scan.unchanged) == (1, 0, 0)
    assert len(paths_in_index(engine)) == 4


def test_changed_file_is_updated_unchanged_is_skipped(engine: Engine, lib: Library) -> None:
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    f = lib.root / "A/1.flac"
    write_tags(f, TagPatch(path=f, set={"title": "Uno"}))
    out = run(engine, lib, f, lib.root / "A/2.mp3")
    assert (out.scan.updated, out.scan.unchanged) == (1, 1)
    with engine.connect() as conn:
        assert (
            conn.execute(select(Track.title).where(Track.path.endswith("1.flac"))).scalar() == "Uno"
        )


def test_deleted_file_and_deleted_folder(engine: Engine, lib: Library) -> None:
    (lib.root / "A/1.flac").unlink()
    assert run(engine, lib, lib.root / "A/1.flac").scan.removed == 1
    shutil.rmtree(lib.root / "B")
    assert run(engine, lib, lib.root / "B").scan.removed == 1
    assert [Path(p).name for p in paths_in_index(engine)] == ["2.mp3"]


def test_renamed_folder_moves_rows(engine: Engine, lib: Library) -> None:
    (lib.root / "A").rename(lib.root / "Z")
    out = run(engine, lib, lib.root / "A", lib.root / "Z")
    assert (out.scan.moved, out.scan.added, out.scan.removed) == (2, 0, 0)
    assert {Path(p).parent.name for p in paths_in_index(engine)} == {"Z", "B"}


def test_folder_event_adds_everything_inside(engine: Engine, lib: Library) -> None:
    lib.add("C/x/1.flac")
    lib.add("C/x/2.flac")
    assert run(engine, lib, lib.root / "C").scan.added == 2


def test_ignores_hidden_non_audio_and_outside_paths(
    engine: Engine, lib: Library, tmp_path: Path
) -> None:
    hidden = lib.add(".A/.1.flac")
    cover = lib.root / "A/cover.jpg"
    cover.write_bytes(b"x")
    outside = tmp_path / "other.flac"
    shutil.copy(lib.root / "A/1.flac", outside)
    out = run(engine, lib, hidden, cover, outside)
    assert out.scan.added == 0 and len(paths_in_index(engine)) == 3


def test_root_event_escalates_without_touching_the_index(engine: Engine, lib: Library) -> None:
    out = reconcile(engine, [lib.root], [str(lib.root.resolve())])
    assert out.needs_full_scan and len(paths_in_index(engine)) == 3


def test_mass_removal_escalates_instead_of_deleting(
    engine: Engine, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rec, "REMOVE_LIMIT", 1)
    shutil.rmtree(lib.root / "A")
    out = run(engine, lib, lib.root / "A")
    assert out.needs_full_scan and out.scan.removed == 0
    assert len(paths_in_index(engine)) == 3


def test_missing_root_is_refused(engine: Engine, lib: Library, tmp_path: Path) -> None:
    with pytest.raises(ScanError):
        reconcile(engine, [tmp_path / "gone"], [])
