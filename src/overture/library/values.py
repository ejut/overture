"""Values already used in the library for a tag, for the edit panel's drop-down suggestions."""

from sqlalchemy import text
from sqlalchemy.orm import Session

# Tag -> how it is stored in `tracks.tags`: a list of strings or one string.
LIST_FIELDS = {"artists", "album_artists", "genres", "composers"}
TEXT_FIELDS = {"album", "comment"}
FIELDS = LIST_FIELDS | TEXT_FIELDS


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def used_values(
    session: Session, field: str, q: str = "", limit: int = 10
) -> list[dict[str, object]]:
    """Distinct values of `field` containing `q` (any case), values starting with `q` first, then
    the most used. Each is `{"value", "tracks"}`. Raises ValueError for a field without values."""
    if field not in FIELDS:
        raise ValueError(f"No suggestions for {field}")
    if field in LIST_FIELDS:
        source = f"tracks, json_each(tracks.tags, '$.{field}') AS j"
        value = "j.value"
    else:
        source = "tracks"
        value = f"json_extract(tracks.tags, '$.{field}')"
    rows = session.execute(
        text(
            f"SELECT {value} AS v, count(*) AS n FROM {source} "  # noqa: S608 - field is whitelisted
            f"WHERE v IS NOT NULL AND v != '' AND v LIKE :like ESCAPE '\\' "
            f"GROUP BY v ORDER BY (v LIKE :start ESCAPE '\\') DESC, n DESC, v LIMIT :limit"
        ),
        {"like": _like(q), "start": _like(q)[1:], "limit": limit},
    )
    return [{"value": v, "tracks": n} for v, n in rows]
