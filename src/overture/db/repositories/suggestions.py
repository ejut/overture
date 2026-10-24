"""Repository for MusicBrainz suggestions (Core-level)."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update

from overture.db.tables import EnrichMiss, EnrichSuggestion, Track


def known_album_keys(conn: Connection) -> set[str]:
    """Albums that already have a suggestion, whatever its status (do not look them up again)."""
    return {k for (k,) in conn.execute(select(EnrichSuggestion.album_key))}


def missed_album_keys(conn: Connection) -> set[str]:
    """Albums an earlier lookup found no confident match for."""
    return {k for (k,) in conn.execute(select(EnrichMiss.album_key))}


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


def library_state(conn: Connection, min_tracks: int) -> dict[str, Any]:
    """How far the library is from having MusicBrainz release ids, album by album.

    matched: every track has a release id; partial: some do (`completable` when they all name the
    same release, so the rest can be filled in without a search); the others have none, and are
    sorted by what is known about them: a suggestion, a lookup that found nothing, too few tracks
    to look up, no album title, or simply not looked up yet (`to_look_up`)."""
    mbid = func.json_extract(Track.tags, "$.musicbrainz_albumid")
    stmt = select(
        Track.album_key,
        func.count().label("tracks"),
        func.count(mbid).label("with_id"),
        func.count(func.distinct(mbid)).label("releases"),
        func.min(mbid).label("release_id"),
    ).group_by(Track.album_key)
    suggested = {
        k: s for k, s in conn.execute(select(EnrichSuggestion.album_key, EnrichSuggestion.status))
    }
    tried = {k: r for k, r in conn.execute(select(EnrichMiss.album_key, EnrichMiss.reason))}
    out: dict[str, Any] = {
        "albums": 0,
        "matched": 0,
        "partial": 0,
        "completable": 0,
        "tracks_without_id": 0,
        "suggested_open": 0,
        "suggested_accepted": 0,
        "suggested_rejected": 0,
        "tried_not_found": 0,
        "tried_unclear": 0,
        "too_few": 0,
        "untitled": 0,
        "to_look_up": 0,
    }
    completable: list[dict[str, Any]] = []
    for r in conn.execute(stmt):
        out["albums"] += 1
        out["tracks_without_id"] += r.tracks - r.with_id
        if r.with_id == r.tracks:
            out["matched"] += 1
        elif r.with_id:
            out["partial"] += 1
            if r.releases == 1:
                out["completable"] += 1
                completable.append({"album_key": r.album_key, "release_id": r.release_id})
        elif r.album_key in suggested:
            out[f"suggested_{suggested[r.album_key]}"] += 1
        elif r.album_key.startswith("folder:"):
            out["untitled"] += 1
        elif r.tracks < min_tracks:
            out["too_few"] += 1
        elif r.album_key in tried:
            out["tried_not_found" if tried[r.album_key] == "not_found" else "tried_unclear"] += 1
        else:
            out["to_look_up"] += 1
    out["completable_albums"] = completable
    return out
