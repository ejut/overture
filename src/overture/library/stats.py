"""Library-wide statistics for the overview page."""

import time
from typing import Any

from sqlalchemy import Engine, case, func, select, text

from overture.db.tables import Track
from overture.tagio.registry import SUPPORTED_EXTENSIONS

_MISSING_FIELDS = (
    "title",
    "artists",
    "album",
    "album_artists",
    "genres",
    "date",
    "cover",
    "musicbrainz_albumid",
)
_CACHE_SECONDS = 30.0
_cache: dict[int, tuple[float, dict[str, Any]]] = {}


def _missing(field: str) -> Any:
    """1 for tracks whose JSON tag `field` is absent, null, empty or an empty list."""
    value = func.json_extract(Track.tags, f"$.{field}")
    return case((value.is_(None) | (value == "") | (value == "[]"), 1), else_=0)


def library_stats(engine: Engine, *, use_cache: bool = True) -> dict[str, Any]:
    """Counts and breakdowns. Cached briefly: it scans the whole index."""
    key = id(engine)
    hit = _cache.get(key)
    if use_cache and hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return hit[1]

    formats = case(
        *[
            (func.lower(Track.path).like(f"%{ext}"), ext.lstrip("."))
            for ext in sorted(SUPPORTED_EXTENSIONS)
        ],
        else_="other",
    )
    decade = func.substr(func.json_extract(Track.tags, "$.date"), 1, 3)
    with engine.connect() as conn:
        totals = conn.execute(
            select(
                func.count(),
                func.count(func.distinct(Track.album_key)),
                func.count(func.distinct(Track.artist_key)),
                func.coalesce(func.sum(Track.size), 0),
                *[func.coalesce(func.sum(_missing(f)), 0) for f in _MISSING_FIELDS],
            )
        ).one()
        by_format = conn.execute(
            select(formats, func.count(), func.coalesce(func.sum(Track.size), 0))
            .group_by(formats)
            .order_by(func.count().desc())
        ).all()
        by_decade = conn.execute(
            select(decade, func.count())
            .where(decade.is_not(None))
            .group_by(decade)
            .order_by(decade)
        ).all()
        genres = conn.execute(
            text(
                "SELECT value, count(*) AS n FROM tracks, json_each(tracks.tags, '$.genres') "
                "GROUP BY value ORDER BY n DESC, value LIMIT 12"
            )
        ).all()

    tracks, albums, artists, size, *missing = totals
    stats = {
        "tracks": tracks,
        "albums": albums,
        "artists": artists,
        "bytes": int(size),
        "missing": dict(zip(_MISSING_FIELDS, map(int, missing), strict=True)),
        "formats": [{"format": f, "tracks": n, "bytes": int(b)} for f, n, b in by_format],
        "decades": [{"decade": f"{d}0s", "tracks": n} for d, n in by_decade if d and d.isdigit()],
        "genres": [{"genre": g, "tracks": n} for g, n in genres],
    }
    _cache[key] = (time.monotonic(), stats)
    return stats
