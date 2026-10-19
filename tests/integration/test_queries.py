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


def test_sorted_listing_is_stable_complete_and_case_insensitive(
    engine: Engine, library: Library
) -> None:
    for i, title in enumerate(["banana", "Apple", "cherry", "apple", "Banana", "Cherry"]):
        library.add(f"{i}.flac", title=title, artists=[f"Art{i % 2}"], album="A", track_number=i)
    scan(engine, [library.root])

    def walk(sort: str, descending: bool, limit: int) -> list[str]:
        out: list[str] = []
        cursor = None
        with Session(engine) as s:
            while True:
                page = queries.list_tracks(
                    s, cursor=cursor, limit=limit, sort=sort, descending=descending
                )
                out += [t.title for t in page.items]
                cursor = page.next_cursor
                if cursor is None:
                    return out

    asc = walk("title", False, 2)
    assert [t.lower() for t in asc] == sorted(t.lower() for t in asc) and len(asc) == 6
    assert sorted(walk("title", True, 2)) == sorted(asc)  # every row exactly once
    assert [t.lower() for t in walk("title", True, 5)] == sorted(
        (t.lower() for t in asc), reverse=True
    )
    assert len(walk("artist", False, 1)) == 6 and len(walk("track", True, 3)) == 6


def test_cursor_from_another_sort_is_rejected(engine: Engine, library: Library) -> None:
    import pytest

    seed(engine, library, 5)
    with Session(engine) as s:
        page = queries.list_tracks(s, limit=2, sort="title")
        assert page.next_cursor
        with pytest.raises(ValueError):
            queries.list_tracks(s, cursor=page.next_cursor, sort="track")
        with pytest.raises(ValueError):
            queries.list_tracks(s, cursor="garbage!", sort="title")
        with pytest.raises(ValueError):
            queries.list_tracks(s, sort="nonsense")


def test_sorted_pages_use_the_index_not_a_full_sort(engine: Engine, library: Library) -> None:
    from sqlalchemy import text

    seed(engine, library, 5)
    with engine.connect() as conn:
        plan = " ".join(
            r[3]
            for r in conn.execute(
                text(
                    "EXPLAIN QUERY PLAN SELECT id FROM tracks "
                    "ORDER BY title COLLATE NOCASE, id LIMIT 10"
                )
            )
        )
    assert "ix_tracks_title_ci" in plan and "TEMP B-TREE" not in plan


def test_artists_group_with_counts_and_paginate(engine: Engine, library: Library) -> None:
    seed(engine, library)
    with Session(engine) as s:
        first = queries.list_artists(s, limit=2)
        rest = queries.list_artists(s, cursor=first.next_cursor, limit=2)
    found = {a.artist: (a.album_count, a.track_count) for a in first.items + rest.items}
    assert found == {"Artist": (1, 25), "Café Tacvba": (1, 1), "Someone": (1, 1)}
    assert first.next_cursor and rest.next_cursor is None


def test_length_and_added_are_stored_sortable_and_survive_a_rescan(
    engine: Engine, library: Library
) -> None:
    seed(engine, library, 5)
    with Session(engine) as s:
        first = queries.list_tracks(s, sort="length").items
        assert all(t.length_s and t.length_s > 0 for t in first)
        assert all(t.added_ns for t in first)
        added = {t.id: t.added_ns for t in first}
    scan(engine, [library.root], force=True)
    with Session(engine) as s:
        again = queries.list_tracks(s, sort="added", descending=True).items
        assert {t.id: t.added_ns for t in again} == added
