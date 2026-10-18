"""Search, grouping and keyset pagination queries.

Lists are paginated by key (`WHERE key > cursor ORDER BY key LIMIT n`), never by offset,
so page cost stays flat however deep the client scrolls. Cursors are opaque strings.
"""

from dataclasses import dataclass

from sqlalchemy import column, func, select, table, text
from sqlalchemy.orm import Session

from overture.db.fts import match_expression
from overture.db.tables import Track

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


@dataclass
class AlbumPage:
    items: list[AlbumSummary]
    next_cursor: str | None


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
    ids: list[int] | None = None,
) -> TrackPage:
    limit = _clamp(limit)
    stmt = select(Track).order_by(Track.path).limit(limit + 1)
    if cursor is not None:
        stmt = stmt.where(Track.path > cursor)
    if album_key is not None:
        stmt = stmt.where(Track.album_key == album_key)
    if artist_key is not None:
        stmt = stmt.where(Track.artist_key == artist_key)
    if folder is not None:
        stmt = stmt.where(Track.folder == folder)
    if ids is not None:
        stmt = stmt.where(Track.id.in_(ids[:MAX_LIMIT]))
    rows = list(session.scalars(stmt))
    more = len(rows) > limit
    rows = rows[:limit]
    return TrackPage(rows, rows[-1].path if more else None)


def list_albums(
    session: Session,
    *,
    cursor: str | None = None,
    limit: int = 100,
    artist_key: str | None = None,
) -> AlbumPage:
    limit = _clamp(limit)
    stmt = (
        select(
            Track.album_key,
            func.min(Track.album),
            func.min(Track.album_artist),
            func.count(),
            func.min(Track.folder),
        )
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


def search_tracks(session: Session, query: str, *, limit: int = 50) -> list[Track]:
    """Prefix full-text search over title, artist, album and path, best match first."""
    match = match_expression(query)
    if match is None:
        return []
    stmt = (
        select(Track)
        .join(_fts, _fts.c.rowid == Track.id)
        .where(text("tracks_fts MATCH :m").bindparams(m=match))
        .order_by(_fts.c.rank)
        .limit(_clamp(limit))
    )
    return list(session.scalars(stmt))
