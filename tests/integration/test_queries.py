from sqlalchemy import Engine
from sqlalchemy.orm import Session

from overture.library import queries
from overture.library.scanner import scan
from tests.conftest import Library


def seed(engine: Engine, library: Library, n: int = 25) -> None:
    for i in range(n):
        library.add(
            f"Artist/Album/{i:02}.flac", title=f"Song {i}", artists=["Artist"], album="Album"
        )
    library.add("Café/Noir/01.mp3", title="Crème brûlée", artists=["Café Tacvba"], album="Noir")
    library.add("Other/x.flac", title="Other", artists=["Someone"], album="Other Album")
    scan(engine, [library.root])


def test_keyset_pagination_visits_every_track_once(engine: Engine, library: Library) -> None:
    seed(engine, library)
    paths: list[str] = []
    cursor = None
    with Session(engine) as s:
        while True:
            page = queries.list_tracks(s, cursor=cursor, limit=7)
            paths += [t.path for t in page.items]
            cursor = page.next_cursor
            if cursor is None:
                break
    assert len(paths) == 27 and paths == sorted(set(paths))


def test_filters(engine: Engine, library: Library) -> None:
    seed(engine, library)
    with Session(engine) as s:
        assert len(queries.list_tracks(s, artist_key="artist", limit=100).items) == 25
        album = queries.list_albums(s, artist_key="artist").items
        assert [(a.album, a.track_count) for a in album] == [("Album", 25)]


def test_albums_group_and_paginate(engine: Engine, library: Library) -> None:
    seed(engine, library)
    with Session(engine) as s:
        first = queries.list_albums(s, limit=2)
        assert len(first.items) == 2 and first.next_cursor
        rest = queries.list_albums(s, cursor=first.next_cursor, limit=2)
        keys = [a.album_key for a in first.items + rest.items]
    assert len(keys) == 3 and keys == sorted(keys) and rest.next_cursor is None


def test_search_prefix_and_diacritics(engine: Engine, library: Library) -> None:
    seed(engine, library)
    with Session(engine) as s:
        assert [t.title for t in queries.search_tracks(s, "creme brul")] == ["Crème brûlée"]
        assert [t.title for t in queries.search_tracks(s, "cafe tac")] == ["Crème brûlée"]
        queries.search_tracks(s, '"; DROP TABLE tracks; --')  # hostile input must not raise
        assert queries.search_tracks(s, "   ") == []


def test_search_follows_updates_and_deletes(engine: Engine, library: Library) -> None:
    path = library.add("a.flac", title="Original Name")
    scan(engine, [library.root])
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    write_tags(path, TagPatch(path=path, set={"title": "Different"}))
    scan(engine, [library.root])
    with Session(engine) as s:
        assert queries.search_tracks(s, "original") == []
        assert len(queries.search_tracks(s, "different")) == 1
    path.unlink()
    library.add("b.flac", title="Other")
    scan(engine, [library.root])
    with Session(engine) as s:
        assert queries.search_tracks(s, "different") == []
