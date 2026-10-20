"""Filters of the browsing lists: tracks lacking a tag, and tracks with open audit findings.

Both come from comma-separated query parameters (`missing=genre,date`, `audit=cover_mismatch`).
Within one parameter any listed item matches; the two parameters narrow each other.
"""

from sqlalchemy import ColumnElement, and_, column, func, or_, select, table, text, true

from overture.db.tables import AuditDismissed, AuditFinding, Track
from overture.library import search
from overture.library.search import TAG_NAMES, missing_condition

# Fields offered by "missing": search name -> label shown in the UI.
MISSING_LABELS = {
    "title": "Title",
    "artist": "Artist",
    "album": "Album",
    "albumartist": "Album artist",
    "date": "Date",
    "genre": "Genre",
    "track": "Track number",
    "cover": "Cover",
    "composer": "Composer",
    "comment": "Comment",
    "mbid": "MusicBrainz album ID",
}


def _names(raw: str | None) -> list[str]:
    return [n.strip().lower() for n in (raw or "").split(",") if n.strip()]


def audit_condition(checks: list[str]) -> ColumnElement[bool]:
    """Tracks named by an open (not dismissed) finding of any of these checks."""
    ids = func.json_each(AuditFinding.track_ids).table_valued("value")
    hit = (
        select(ids.c.value)
        .select_from(AuditFinding)
        .join(ids, true())
        .where(
            AuditFinding.check_name.in_(checks),
            AuditFinding.fingerprint.not_in(select(AuditDismissed.fingerprint)),
        )
    )
    return Track.id.in_(hit)


def find_condition(find: str) -> ColumnElement[bool] | None:
    """Tracks matching typed text (the search language: words, `artist:x`, `year:1990..1999`, ...),
    or None when it holds nothing to match. ValueError when a qualifier is misused."""
    parsed = search.parse(find)
    if parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    parts: list[ColumnElement[bool]] = list(parsed.filters)
    if parsed.fts is not None:
        fts = table("tracks_fts", column("rowid"))
        hit = select(fts.c.rowid).where(text("tracks_fts MATCH :m").bindparams(m=parsed.fts))
        parts.append(Track.id.in_(hit))
    return and_(*parts) if parts else None


def conditions(
    missing: str | None = None, audit: str | None = None, find: str | None = None
) -> list[ColumnElement[bool]]:
    """SQL conditions on `tracks` for the filter parameters; ValueError on an unknown field."""
    result: list[ColumnElement[bool]] = []
    if find and (typed := find_condition(find)) is not None:
        result.append(typed)
    fields = _names(missing)
    unknown = [f for f in fields if f not in MISSING_LABELS]
    if unknown:
        raise ValueError(f"unknown field(s) for missing: {', '.join(unknown)}")
    if fields:
        result.append(or_(*[missing_condition(TAG_NAMES[f]) for f in fields]))
    checks = _names(audit)
    if checks:
        result.append(audit_condition(checks))
    return result
