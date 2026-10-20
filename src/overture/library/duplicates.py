"""Comparing the copies of a duplicated track, and suggesting which one to keep."""

import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from overture.db.tables import Track

LOSSLESS = frozenset({"flac", "wav", "aif", "aiff", "ape", "wv", "tta", "dsf", "dff", "alac"})
# Rated in 32 kbps steps so that a re-encode a few kbps higher does not beat a better file.
_BITRATE_STEP = 32_000


@dataclass
class Copy:
    id: int
    path: str
    format: str
    size: int
    length_s: float | None
    bitrate: int | None  # bits per second, from size and length
    tag_count: int
    has_cover: bool
    added_ns: int | None
    mtime_ns: int
    title: str
    artist: str
    album: str
    track_number: int | None


def _tag_count(tags: dict[str, Any]) -> int:
    return sum(1 for v in tags.values() if v not in (None, "", [], False))


def describe(session: Session, ids: list[int]) -> list[Copy]:
    rows = session.execute(select(Track).where(Track.id.in_(ids)).order_by(Track.path)).scalars()
    out = []
    for t in rows:
        length = t.length_s or None
        out.append(
            Copy(
                id=t.id,
                path=t.path,
                format=os.path.splitext(t.path)[1].lstrip(".").lower(),
                size=t.size,
                length_s=length,
                bitrate=int(t.size * 8 / length) if length else None,
                tag_count=_tag_count(t.tags),
                has_cover=bool(t.tags.get("cover")),
                added_ns=t.added_ns,
                mtime_ns=t.mtime_ns,
                title=t.title,
                artist=t.artist,
                album=t.album,
                track_number=t.track_number,
            )
        )
    return out


def _rank(c: Copy) -> tuple[Any, ...]:
    """Higher is better: lossless, then bitrate, then more complete tags and a cover; ties go
    to the file that has been in the library longest, then to the shorter path."""
    return (
        c.format in LOSSLESS,
        (c.bitrate or 0) // _BITRATE_STEP,
        c.tag_count,
        c.has_cover,
        -(c.added_ns or c.mtime_ns),
        -len(c.path),
        c.path,
    )


def suggest_keep(copies: list[Copy]) -> int:
    return max(copies, key=_rank).id
