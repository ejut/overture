from pathlib import Path

import pytest
from mutagen.flac import FLAC

from overture import demo
from overture.config import get_settings
from overture.demo import catalog
from overture.demo.providers import DemoCoverArt, DemoCoverFinder, DemoMusicBrainz
from overture.providers.base import ProviderError
from overture.tagio.registry import read_tags


@pytest.fixture
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    root = tmp_path / "music"
    assert demo.seed(root) == sum(len(a.tracks) for a in catalog.ALBUMS)
    yield root
    get_settings.cache_clear()


def test_the_demo_library_has_lengths_covers_and_its_flaws(library: Path) -> None:
    pines = sorted((library / "The Velvet Pines" / "Northern Lights Hotel").iterdir())
    first = read_tags(pines[0])
    assert first.title == "lobby at dawn" and first.cover  # lower-case titles, embedded cover
    assert read_tags(pines[-1]).artists == ["the velvet pines"]  # one song spells it differently
    assert round(FLAC(pines[0]).info.length) == 3 * 60 + 12  # type: ignore[no-untyped-call]
    paper = next((library / "Mira Solberg" / "Paper Boats").iterdir())
    assert read_tags(paper).cover is None and read_tags(paper).date == "2019"
    rust = next((library / "The Hollow Crowns" / "Rust & Thunder").iterdir())
    assert FLAC(rust)["date"] == ["30.04.1979"]  # type: ignore[no-untyped-call]
    assert {p.name for p in (library / "Coastline Radio").iterdir()} == {
        "Live at the Pier [Disc 1]",
        "Live at the Pier [Disc 2]",
    }


def test_settings_accounts_and_uploads_are_refused() -> None:
    assert demo.blocked("PUT", "/api/settings")
    assert demo.blocked("DELETE", "/api/users/3")
    assert demo.blocked("POST", "/api/artwork")
    assert not demo.blocked("GET", "/api/settings")
    assert not demo.blocked("POST", "/api/changesets")
    assert not demo.blocked("POST", "/api/artworks")


def test_stand_ins_answer_from_the_catalogue() -> None:
    mb = DemoMusicBrainz()
    hits = mb.search_releases("Velvet Pines", "Northern Lights Hotel")
    assert [c.score for c in hits] == [100, 90]
    release = mb.get_release(hits[0].id)
    assert [t.title for t in release.tracks][:2] == ["Lobby at Dawn", "Room 214"]
    deluxe = mb.get_release(hits[1].id)
    assert len(deluxe.tracks) == len(release.tracks) + 2
    assert mb.search_releases("Tilde & The Commas", "Punctuation") == []  # not "known"
    with pytest.raises(ProviderError):
        mb.get_release("00000000-0000-4000-8000-000000000000")
    assert DemoCoverArt().front(hits[0].id)[:3] == b"\xff\xd8\xff"  # a JPEG
    finder = DemoCoverFinder()
    found = finder.find("Mira Solberg", "Paper Boats")
    assert [c.source for c in found] == ["Apple Music", "Deezer"]
    assert finder.fetch(found[0].url) != finder.fetch(found[1].url)


def test_a_two_disc_album_is_split_the_same_way_locally_and_on_the_release() -> None:
    album = next(a for a in catalog.ALBUMS if a.discs == 2)
    release = DemoMusicBrainz().get_release(album.release_id)
    assert release.disc_totals == {1: 5, 2: 4}
