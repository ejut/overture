"""Everything about one album, gathered for the album page."""

import os
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from overture.db.tables import EnrichSuggestion, Track


@dataclass
class AlbumDetail:
    album_key: str
    album: str
    album_artist: str
    artist_key: str
    track_count: int
    disc_count: int
    total_length_s: float
    tracks_without_length: int
    total_size: int
    years: list[str]
    genres: list[str]
    formats: dict[str, int]
    folders: list[str]
    cover: str | None
    release_ids: list[str]
    tracks_without_release_id: int
    track_ids: list[int] = field(default_factory=list)
    suggestion: EnrichSuggestion | None = None


def _ordered(values: list[str]) -> list[str]:
    """Distinct non-empty values, most common first."""
    counts: dict[str, int] = {}
    for v in values:
        if v:
            counts[v] = counts.get(v, 0) + 1
    return sorted(counts, key=lambda v: (-counts[v], v))


def album_detail(session: Session, album_key: str) -> AlbumDetail | None:
    rows = session.execute(
        select(
            Track.id,
            Track.path,
            Track.folder,
            Track.size,
            Track.length_s,
            Track.album,
            Track.album_artist,
            Track.artist_key,
            Track.disc_number,
            Track.tags,
        )
        .where(Track.album_key == album_key)
        .order_by(Track.path)
    ).all()
    if not rows:
        return None
    tags: list[dict[str, Any]] = [r.tags for r in rows]
    formats: dict[str, int] = {}
    for r in rows:
        ext = os.path.splitext(r.path)[1].lstrip(".").lower() or "?"
        formats[ext] = formats.get(ext, 0) + 1
    release_ids = [t.get("musicbrainz_albumid") or "" for t in tags]
    return AlbumDetail(
        album_key=album_key,
        album=_ordered([r.album for r in rows])[0] if any(r.album for r in rows) else "",
        album_artist=_ordered([r.album_artist for r in rows])[0]
        if any(r.album_artist for r in rows)
        else "",
        artist_key=rows[0].artist_key,
        track_count=len(rows),
        disc_count=len({r.disc_number or 1 for r in rows}),
        total_length_s=sum(r.length_s or 0 for r in rows),
        tracks_without_length=sum(1 for r in rows if not r.length_s),
        total_size=sum(r.size for r in rows),
        years=sorted({(t.get("date") or "")[:4] for t in tags} - {""}),
        genres=_ordered([g for t in tags for g in t.get("genres") or []]),
        formats=dict(sorted(formats.items(), key=lambda kv: -kv[1])),
        folders=sorted({r.folder for r in rows}),
        cover=next((t["cover"] for t in tags if t.get("cover")), None),
        release_ids=_ordered(release_ids),
        tracks_without_release_id=sum(1 for rid in release_ids if not rid),
        track_ids=[r.id for r in rows],
        suggestion=session.scalars(
            select(EnrichSuggestion).where(EnrichSuggestion.album_key == album_key)
        ).first(),
    )
