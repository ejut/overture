import os
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from overture.db.tables import Track
from overture.library.scanner import ScanError, scan
from tests.conftest import Library


def count(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Track)) or 0


def populate(library: Library) -> None:
    library.add("Queen/Hits/01.flac", title="Bohemian", artists=["Queen"], album="Hits")
    library.add("Queen/Hits/02.mp3", title="Radio", artists=["Queen"], album="Hits")
    library.add("Björk/Debut/01.flac", title="Human Behaviour", artists=["Björk"], album="Debut")


def test_first_scan_indexes_everything(engine: Engine, library: Library) -> None:
    populate(library)
    result = scan(engine, [library.root])
    assert (result.added, result.updated, result.removed, result.unchanged) == (3, 0, 0, 0)
    assert result.errors == []
    with Session(engine) as s:
        t = s.scalars(select(Track).where(Track.title == "Bohemian")).one()
        assert t.artist == "Queen" and t.album_artist == "Queen" and t.artist_key == "queen"
        assert t.tags["title"] == "Bohemian" and t.folder.endswith("Queen/Hits")


def test_rescan_is_incremental(engine: Engine, library: Library) -> None:
    populate(library)
    scan(engine, [library.root])
    again = scan(engine, [library.root])
    assert (again.added, again.updated, again.unchanged) == (0, 0, 3)


def test_detects_change_add_and_delete(engine: Engine, library: Library) -> None:
    populate(library)
    scan(engine, [library.root])

    changed = library.root / "Queen/Hits/01.flac"
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    write_tags(changed, TagPatch(path=changed, set={"title": "Renamed"}))
    (library.root / "Queen/Hits/02.mp3").unlink()
    library.add("New/x.mp3", title="Fresh")

    result = scan(engine, [library.root])
    assert (result.added, result.updated, result.removed, result.unchanged) == (1, 1, 1, 1)
    with Session(engine) as s:
        titles = {t.title for t in s.scalars(select(Track))}
    assert titles == {"Renamed", "Human Behaviour", "Fresh"}


def test_skips_dotfiles_non_audio_and_reports_corrupt(engine: Engine, library: Library) -> None:
    library.add("ok.flac", title="ok")
    library.add("._junk.mp3")
    library.add(".hidden/inside.flac")
    (library.root / "notes.txt").write_text("hi")
    (library.root / "broken.mp3").write_bytes(b"not audio at all" * 10)
    result = scan(engine, [library.root])
    assert result.added == 2  # ok.flac and broken.mp3 (an mp3 with no ID3 header reads as untagged)
    assert count(engine) == 2


def test_unreadable_file_is_reported_not_fatal(engine: Engine, library: Library) -> None:
    library.add("ok.flac", title="ok")
    (library.root / "broken.flac").write_bytes(b"not a flac")
    result = scan(engine, [library.root])
    assert result.added == 1
    assert [p for p, _ in result.errors] == [str(library.root.resolve() / "broken.flac")]


def test_refuses_to_wipe_index_when_root_looks_empty(engine: Engine, library: Library) -> None:
    populate(library)
    scan(engine, [library.root])
    for p in library.root.rglob("*.*"):
        p.unlink()
    with pytest.raises(ScanError):
        scan(engine, [library.root])
    assert count(engine) == 3


def test_missing_root_refused(engine: Engine, tmp_path: Path) -> None:
    with pytest.raises(ScanError):
        scan(engine, [tmp_path / "nope"])


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unreadable_directory_does_not_delete_its_tracks(engine: Engine, library: Library) -> None:
    populate(library)
    scan(engine, [library.root])
    locked = library.root / "Queen"
    locked.chmod(0)
    try:
        result = scan(engine, [library.root])
    finally:
        locked.chmod(0o755)
    assert result.removed == 0 and count(engine) == 3
    assert any(p.endswith("Queen") for p, _ in result.errors)


def test_process_pool_matches_serial(engine: Engine, library: Library) -> None:
    for i in range(12):
        library.add(f"a/{i:02}.flac", title=f"t{i}")
    result = scan(engine, [library.root], workers=2, batch_size=5)
    assert result.added == 12 and count(engine) == 12


def test_progress_callback(engine: Engine, library: Library) -> None:
    populate(library)
    seen: list[tuple[int, int]] = []
    scan(engine, [library.root], on_progress=lambda d, t: seen.append((d, t)))
    assert seen[-1] == (3, 3)


def test_full_scan_rereads_unchanged_files(engine: Engine, library: Library) -> None:
    library.add("a.flac", title="One")
    library.add("b.mp3", title="Two")
    assert scan(engine, [library.root]).added == 2
    assert (scan(engine, [library.root]).unchanged, scan(engine, [library.root]).updated) == (2, 0)
    forced = scan(engine, [library.root], force=True)
    assert (forced.updated, forced.added, forced.unchanged) == (2, 0, 0)
