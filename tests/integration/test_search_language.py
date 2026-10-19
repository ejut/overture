import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from overture.library import queries, search
from overture.library.scanner import scan
from tests.conftest import Library


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add(
        "a/1.flac",
        title="Airbag",
        artists=["Radiohead"],
        album="OK Computer",
        date="1997-05-21",
        genres=["Alternative Rock"],
        track_number=1,
    )
    library.add(
        "a/2.mp3",
        title="Paranoid Android",
        artists=["Radiohead"],
        album="OK Computer",
        date="1997",
        genres=["Rock"],
        track_number=2,
    )
    library.add(
        "b/1.flac",
        title="Hunter",
        artists=["Björk"],
        album="Homogenic",
        date="1997",
        genres=["Electronic"],
        track_number=1,
    )
    library.add(
        "c/1.opus", title="So What", artists=["Miles Davis"], album="Kind of Blue", date="1959"
    )
    library.add("c/2.m4a", title="Air Mail", artists=["Someone"], album="Radiohead Tribute")
    scan(engine, [library.root])
    return library


def titles(engine: Engine, q: str) -> list[str]:
    with Session(engine) as s:
        return sorted(t.title for t in queries.search_tracks(s, q, limit=50))


def test_plain_words_still_work_with_accents_and_prefixes(engine: Engine, lib: Library) -> None:
    assert titles(engine, "bjork hunt") == ["Hunter"]
    assert titles(engine, "OK comp") == ["Airbag", "Paranoid Android"]
    assert titles(engine, "   ") == [] and titles(engine, '""') == []


def test_column_filters_disambiguate(engine: Engine, lib: Library) -> None:
    assert titles(engine, "radiohead") == [
        "Air Mail",
        "Airbag",
        "Paranoid Android",
    ]  # album + artist
    assert titles(engine, "artist:radiohead") == ["Airbag", "Paranoid Android"]
    assert titles(engine, "album:radiohead") == ["Air Mail"]
    assert titles(engine, 'album:"ok computer" title:air') == ["Airbag"]
    assert titles(engine, "title:air") == ["Air Mail", "Airbag"]
    assert titles(engine, "path:c/ artist:miles") == ["So What"]


def test_year_genre_format_filters(engine: Engine, lib: Library) -> None:
    assert titles(engine, "year:1997") == ["Airbag", "Hunter", "Paranoid Android"]
    assert titles(engine, "year:1950..1960") == ["So What"]
    assert titles(engine, "year:1960-1990") == []
    assert titles(engine, "genre:rock") == [
        "Airbag",
        "Paranoid Android",
    ]  # substring, case-insensitive
    assert titles(engine, "format:flac") == ["Airbag", "Hunter"]
    assert titles(engine, "ext:.opus") == ["So What"]
    assert titles(engine, "artist:radiohead format:mp3") == ["Paranoid Android"]


def test_has_missing_and_negation(engine: Engine, lib: Library) -> None:
    assert titles(engine, "missing:genre") == ["Air Mail", "So What"]
    assert titles(engine, "has:genre year:1997") == ["Airbag", "Hunter", "Paranoid Android"]
    assert titles(engine, "missing:cover") == sorted(
        ["Airbag", "Paranoid Android", "Hunter", "So What", "Air Mail"]
    )
    assert titles(engine, "has:cover") == []
    assert titles(engine, "year:1997 -genre:rock") == ["Hunter"]
    assert titles(engine, "-format:flac artist:radiohead") == ["Paranoid Android"]
    assert titles(engine, "missing:date") == ["Air Mail"]


def test_filters_only_queries_list_by_path_and_text_ranks(engine: Engine, lib: Library) -> None:
    with Session(engine) as s:
        only_filters = [t.path for t in queries.search_tracks(s, "year:1997")]
    assert only_filters == sorted(only_filters)


def test_bad_filters_are_reported_not_guessed(engine: Engine, lib: Library) -> None:
    for q in ("year:abc", "format:xyz", "has:nothing", "missing:nothing"):
        with Session(engine) as s, pytest.raises(queries.SearchError):
            queries.search_tracks(s, q)


def test_unknown_prefixes_are_plain_text_and_hostile_input_is_inert(
    engine: Engine, lib: Library
) -> None:
    assert titles(engine, "foo:bar") == []
    for hostile in (
        '"; DROP TABLE tracks; --',
        "artist:'",
        "title:(",
        "genre:%",
        "genre:\\",
        'x:"unterminated',
        "artist:* OR title:*",
        "NEAR(a b)",
        "title:a AND",
    ):
        titles(engine, hostile)  # must not raise (SearchError is for filters only)
    assert titles(engine, "genre:%") == []  # LIKE wildcards are escaped
    assert len(titles(engine, "year:1997")) == 3  # table intact


def test_parser_output_shape() -> None:
    p = search.parse('artist:"the beatles" abbey road -has:cover year:1969')
    assert (
        p.fts == 'artist : "the beatles" "abbey"* "road"*' and len(p.filters) == 2 and not p.errors
    )
    assert search.parse("albumartist:bjork").fts == 'album_artist : "bjork"*'
    assert search.parse("").fts is None and search.parse("-x").fts == '"x"*'


def test_search_api_reports_filter_errors(client, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/api/search", params={"q": "year:abc"})
    assert r.status_code == 422 and "year" in r.json()["detail"]
    assert client.get("/api/search", params={"q": "has:cover"}).status_code == 200


def test_search_pages_are_exact_for_ranked_and_filter_only_queries(
    engine: Engine, library: Library
) -> None:
    for i in range(25):
        library.add(f"{i:02d}.flac", title=f"Song {i % 5}", artists=["Band"], album=f"Album {i}")
    scan(engine, [library.root])

    def walk(q: str, limit: int) -> list[int]:
        ids: list[int] = []
        cursor = None
        with Session(engine) as s:
            while True:
                page = queries.search_page(s, q, cursor=cursor, limit=limit)
                ids += [t.id for t in page.items]
                cursor = page.next_cursor
                if cursor is None:
                    return ids

    ranked = walk("song", 4)  # many equal ranks: the id tie-break keeps pages exact
    assert len(ranked) == 25 == len(set(ranked))
    assert walk("missing:genre", 7) == walk("missing:genre", 100)  # same order at any page size
    filtered = walk("artist:band", 6)
    assert len(filtered) == 25 == len(set(filtered))
    assert len(walk("missing:cover", 10)) == 25
    with Session(engine) as s:
        with pytest.raises(ValueError):
            queries.search_page(s, "missing:cover", cursor="bogus")
        text_cursor = queries.search_page(s, "song", limit=3).next_cursor
        assert (
            text_cursor
            and len(queries.search_page(s, "song", cursor=text_cursor, limit=3).items) == 3
        )
