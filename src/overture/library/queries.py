"""Search, grouping and keyset pagination queries.

Lists are paginated by key (`WHERE key > cursor ORDER BY key LIMIT n`), never by offset,
so page cost stays flat however deep the client scrolls. Cursors are opaque strings.
"""

import base64
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, collate, column, func, select, table, tuple_
from sqlalchemy.orm import Session

from overture.db.tables import Track
from overture.library import search

MAX_LIMIT = 500

_fts = table("tracks_fts", column("rowid"), column("rank"))


@dataclass
class TrackPage:
    items: list[Track]
    next_cursor: str | None


@dataclass
class AlbumSummary:
    album_key: str
    album: str
    album_artist: str
    track_count: int
    folder: str
    cover: str | None = None  # SHA-1 of an embedded cover used by some track of the album


@dataclass
class AlbumPage:
    items: list[AlbumSummary]
    next_cursor: str | None


@dataclass
class ArtistSummary:
    artist_key: str
    artist: str
    album_count: int
    track_count: int


@dataclass
class ArtistPage:
    items: list[ArtistSummary]
    next_cursor: str | None


class InvalidCursorError(ValueError):
    pass


def _nocase(col: Any) -> ColumnElement[Any]:
    return collate(col, "NOCASE")


# sort name -> (SQL expressions to order by, the matching values of a row for the cursor).
# Text sorts are case-insensitive and backed by indexes (see migration 0005); the row id is
# always appended as a tie-breaker, which is what makes the cursor exact.
SORTS: dict[str, tuple[list[Any], Callable[[Track], list[Any]]]] = {
    "path": ([Track.path], lambda t: [t.path]),
    "title": ([_nocase(Track.title)], lambda t: [t.title]),
    "artist": ([_nocase(Track.artist)], lambda t: [t.artist]),
    "album": ([_nocase(Track.album)], lambda t: [t.album]),
    "album_artist": ([_nocase(Track.album_artist)], lambda t: [t.album_artist]),
    "track": (
        [func.coalesce(Track.disc_number, 0), func.coalesce(Track.track_number, 0)],
        lambda t: [t.disc_number or 0, t.track_number or 0],
    ),
    # Rows without a value sort as 0, so they group at one end.
    "length": ([func.coalesce(Track.length_s, 0)], lambda t: [t.length_s or 0]),
    "added": ([func.coalesce(Track.added_ns, 0)], lambda t: [t.added_ns or 0]),
}


def encode_cursor(values: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values).encode()).decode().rstrip("=")


def decode_cursor(cursor: str, width: int) -> list[Any]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except ValueError:
        raise InvalidCursorError("malformed cursor") from None
    if not isinstance(values, list) or len(values) != width + 1:
        raise InvalidCursorError("cursor does not match the requested sort")
    return values


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


def list_tracks(
    session: Session,
    *,
    cursor: str | None = None,
    limit: int = 100,
    album_key: str | None = None,
    artist_key: str | None = None,
    folder: str | None = None,
    recursive: bool = False,
    ids: list[int] | None = None,
    sort: str = "path",
    descending: bool = False,
    where: Sequence[ColumnElement[bool]] = (),
) -> TrackPage:
    if sort not in SORTS:
        raise ValueError(f"unknown sort {sort!r}; choose from {', '.join(SORTS)}")
    limit = _clamp(limit)
    exprs, values_of = SORTS[sort]
    keys = [*exprs, Track.id]
    order = [k.desc() if descending else k.asc() for k in keys]
    stmt = select(Track).where(*where).order_by(*order).limit(limit + 1)
    if cursor is not None:
        after = decode_cursor(cursor, len(exprs))
        row = tuple_(*keys)
        stmt = stmt.where(row < tuple_(*after) if descending else row > tuple_(*after))
    if album_key is not None:
        stmt = stmt.where(Track.album_key == album_key)
    if artist_key is not None:
        stmt = stmt.where(Track.artist_key == artist_key)
    if folder is not None:
        inside = Track.folder == folder
        if recursive:
            inside = inside | Track.folder.startswith(folder.rstrip("/") + "/", autoescape=True)
        stmt = stmt.where(inside)
    if ids is not None:
        stmt = stmt.where(Track.id.in_(ids[:MAX_LIMIT]))
    rows = list(session.scalars(stmt))
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor([*values_of(rows[-1]), rows[-1].id]) if more else None
    return TrackPage(rows, next_cursor)


def folder_counts(
    session: Session, where: Sequence[ColumnElement[bool]] = ()
) -> list[tuple[str, int]]:
    """Every folder that holds tracks directly, with how many (only tracks passing `where`)."""
    rows = session.execute(select(Track.folder, func.count()).where(*where).group_by(Track.folder))
    return [(f, n) for f, n in rows]


def list_albums(
    session: Session,
    *,
    cursor: str | None = None,
    limit: int = 100,
    artist_key: str | None = None,
    where: Sequence[ColumnElement[bool]] = (),
) -> AlbumPage:
    limit = _clamp(limit)
    stmt = (
        select(
            Track.album_key,
            func.min(Track.album),
            func.min(Track.album_artist),
            func.count(),
            func.min(Track.folder),
            func.max(func.json_extract(Track.tags, "$.cover")),
        )
        .where(*where)
        .group_by(Track.album_key)
        .order_by(Track.album_key)
        .limit(limit + 1)
    )
    if cursor is not None:
        stmt = stmt.where(Track.album_key > cursor)
    if artist_key is not None:
        stmt = stmt.where(Track.artist_key == artist_key)
    rows = [AlbumSummary(*r) for r in session.execute(stmt)]
    more = len(rows) > limit
    rows = rows[:limit]
    return AlbumPage(rows, rows[-1].album_key if more else None)


def list_artists(
    session: Session,
    *,
    cursor: str | None = None,
    limit: int = 100,
    where: Sequence[ColumnElement[bool]] = (),
) -> ArtistPage:
    """Main artists (album artist, else first track artist) with album and track counts."""
    limit = _clamp(limit)
    stmt = (
        select(
            Track.artist_key,
            func.min(Track.album_artist),
            func.count(func.distinct(Track.album_key)),
            func.count(),
        )
        .where(*where)
        .group_by(Track.artist_key)
        .order_by(Track.artist_key)
        .limit(limit + 1)
    )
    if cursor is not None:
        stmt = stmt.where(Track.artist_key > cursor)
    rows = [ArtistSummary(*r) for r in session.execute(stmt)]
    more = len(rows) > limit
    rows = rows[:limit]
    return ArtistPage(rows, rows[-1].artist_key if more else None)


class SearchError(ValueError):
    """The query used a filter incorrectly (message is safe to show)."""


def search_page(
    session: Session,
    query: str,
    *,
    cursor: str | None = None,
    limit: int = 100,
    where: Sequence[ColumnElement[bool]] = (),
) -> TrackPage:
    """One page of search results; see library.search for the query language.

    Text queries are ordered by relevance, filter-only queries by path; either way the cursor
    carries the last row's sort value plus its id, so pages are exact and cost the same at any
    depth."""
    parsed = search.parse(query)
    if parsed.errors:
        raise SearchError("; ".join(parsed.errors))
    parsed.filters.extend(where)
    if parsed.fts is None and not parsed.filters:
        return TrackPage([], None)
    limit = _clamp(limit)
    ranked = parsed.fts is not None
    stmt = search.search_statement(parsed, limit + 1)
    if ranked:
        stmt = stmt.add_columns(_fts.c.rank).order_by(None).order_by(_fts.c.rank, Track.id)
        order = tuple_(_fts.c.rank, Track.id)
    else:
        stmt = stmt.order_by(None).order_by(Track.path, Track.id)
        order = tuple_(Track.path, Track.id)
    if cursor is not None:
        after = decode_cursor(cursor, 1)
        stmt = stmt.where(order > tuple_(*after))
    rows = list(session.execute(stmt))
    more = len(rows) > limit
    rows = rows[:limit]
    if not rows:
        return TrackPage([], None)
    last = rows[-1]
    next_cursor = encode_cursor([last[1] if ranked else last[0].path, last[0].id]) if more else None
    return TrackPage([r[0] for r in rows], next_cursor)


def search_tracks(session: Session, query: str, *, limit: int = 50) -> list[Track]:
    """The first page of a search (relevance order for text queries)."""
    return search_page(session, query, limit=limit).items
