"""Repository for MusicBrainz suggestions (Core-level)."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update

from overture.db.tables import EnrichMiss, EnrichSuggestion, Track


def known_album_keys(conn: Connection) -> set[str]:
    """Albums that already have a suggestion, whatever its status (do not look them up again)."""
    return {k for (k,) in conn.execute(select(EnrichSuggestion.album_key))}


def add(conn: Connection, **values: Any) -> None:
    conn.execute(insert(EnrichSuggestion).values(**values))


def list_page(conn: Connection, *, status: str, after_id: int, limit: int) -> list[Row[Any]]:
    stmt = (
        select(EnrichSuggestion)
        .where(EnrichSuggestion.status == status, EnrichSuggestion.id > after_id)
        .order_by(EnrichSuggestion.id)
        .limit(limit)
    )
    return list(conn.execute(stmt))


def get_many(conn: Connection, ids: Sequence[int], status: str = "open") -> list[Row[Any]]:
    stmt = select(EnrichSuggestion).where(
        EnrichSuggestion.id.in_(list(ids)), EnrichSuggestion.status == status
    )
    return list(conn.execute(stmt))


def counts(conn: Connection) -> dict[str, int]:
    rows = conn.execute(
        select(EnrichSuggestion.status, func.count()).group_by(EnrichSuggestion.status)
    )
    return {s: n for s, n in rows}


def set_status(conn: Connection, ids: Sequence[int], status: str) -> None:
    conn.execute(
        update(EnrichSuggestion).where(EnrichSuggestion.id.in_(list(ids))).values(status=status)
    )


def record_miss(conn: Connection, album_key: str, **values: Any) -> None:
    """Remember why `album_key` had no confident match (replacing an earlier note)."""
    conn.execute(delete(EnrichMiss).where(EnrichMiss.album_key == album_key))
    conn.execute(insert(EnrichMiss).values(album_key=album_key, **values))


def clear_miss(conn: Connection, album_key: str) -> None:
    conn.execute(delete(EnrichMiss).where(EnrichMiss.album_key == album_key))


def unmatched_albums(conn: Connection) -> list[dict[str, Any]]:
    """Albums with no MusicBrainz release id on any track and no suggestion, with the lookup's
    notes about them (None when it has not looked at them), sorted by album key."""
    mbid = func.json_extract(Track.tags, "$.musicbrainz_albumid")
    stmt = (
        select(
            Track.album_key,
            func.count().label("track_count"),
            func.min(Track.album).label("album"),
            func.min(Track.album_artist).label("album_artist"),
            func.min(Track.folder).label("folder"),
        )
        .group_by(Track.album_key)
        .having(func.max(mbid).is_(None))
        .order_by(Track.album_key)
    )
    known = known_album_keys(conn)
    notes = {r.album_key: r for r in conn.execute(select(EnrichMiss))}
    out: list[dict[str, Any]] = []
    for r in conn.execute(stmt):
        if r.album_key in known:
            continue
        row = dict(r._mapping)
        row["miss"] = notes.get(r.album_key)
        out.append(row)
    return out
