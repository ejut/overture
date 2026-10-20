"""Search query language.

Plain words are prefix-matched against title, artist, album, album artist and path (full-text,
accent- and case-insensitive). On top of that:

    artist:radiohead  album:"ok computer"  title:air  albumartist:bjork  path:jazz
                                one column (title, artist, album, albumartist, path)
    year:1997  year:1990..1999  release year
    genre:rock  format:flac     genre substring, file format
    has:cover  missing:genre    (also date album title artist albumartist mbid composer comment)
    -genre:rock  -has:cover     negate a filter

Everything is turned into bound SQL parameters or a sanitized FTS5 expression; user text is never
interpolated. Unknown `word:` prefixes are just text.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    and_,
    cast,
    exists,
    func,
    not_,
    or_,
    select,
    text,
)

from overture.db.tables import Track
from overture.tagio.registry import SUPPORTED_EXTENSIONS

_TOKEN = re.compile(r'(-?)(?:(\w+):)?("[^"]*"|\S+)')
_WORD = re.compile(r"\w+")
_YEAR = re.compile(r"^(\d{4})(?:\s*(?:\.\.|-)\s*(\d{4}))?$")

# search name -> FTS column
FTS_COLUMNS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "albumartist": "album_artist",
    "album_artist": "album_artist",
    "path": "path",
}
# has:/missing: name -> JSON tag
TAG_NAMES = {
    "cover": "cover",
    "genre": "genres",
    "date": "date",
    "album": "album",
    "title": "title",
    "artist": "artists",
    "albumartist": "album_artists",
    "mbid": "musicbrainz_albumid",
    "composer": "composers",
    "comment": "comment",
    "track": "track_number",
    "compilation": "compilation",
}
FILTER_NAMES = {"year", "genre", "format", "ext", "has", "missing"}


@dataclass
class ParsedQuery:
    fts: str | None = None
    filters: list[ColumnElement[bool]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _phrase(raw: str) -> str | None:
    words = _WORD.findall(raw)
    if not words:
        return None
    if raw.startswith('"'):
        return f'"{" ".join(words)}"'
    return " ".join(f'"{w}"*' for w in words)


def _like(value: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", value.strip().lower()) + "%"


def missing_condition(tag: str) -> ColumnElement[bool]:
    value = func.json_extract(Track.tags, f"$.{tag}")
    return or_(value.is_(None), value == "", value == "[]")


def _filter(name: str, value: str, negate: bool) -> ColumnElement[bool] | str:
    """A SQL condition for a filter, or an error message."""
    value = value.strip().strip('"')
    cond: Any
    if name == "year":
        m = _YEAR.match(value)
        if not m:
            return f"year: expected 1997 or 1990..1999, got {value!r}"
        low, high = int(m.group(1)), int(m.group(2) or m.group(1))
        year = cast(func.substr(func.json_extract(Track.tags, "$.date"), 1, 4), Integer)
        cond = and_(year >= min(low, high), year <= max(low, high))
    elif name == "genre":
        genres = func.json_each(Track.tags, "$.genres").table_valued("value")
        cond = exists().where(func.lower(genres.c.value).like(_like(value), escape="\\"))
    elif name in ("format", "ext"):
        ext = "." + value.lower().lstrip(".")
        if ext not in SUPPORTED_EXTENSIONS:
            return f"format: unknown format {value!r}"
        cond = func.lower(Track.path).like(f"%{ext}")
    elif name in ("has", "missing"):
        tag = TAG_NAMES.get(value.lower())
        if tag is None:
            return f"{name}: unknown field {value!r} (try {', '.join(sorted(TAG_NAMES))})"
        cond = missing_condition(tag) if name == "missing" else not_(missing_condition(tag))
    else:  # pragma: no cover - guarded by FILTER_NAMES
        return f"unknown filter {name!r}"
    result: ColumnElement[bool] = not_(cond) if negate else cond
    return result


def parse(query: str) -> ParsedQuery:
    parsed = ParsedQuery()
    terms: list[str] = []
    for negate, name, raw in _TOKEN.findall(query):
        name = name.lower()
        if name in FILTER_NAMES:
            result = _filter(name, raw, bool(negate))
            if isinstance(result, str):
                parsed.errors.append(result)
            else:
                parsed.filters.append(result)
        elif name in FTS_COLUMNS and not negate:
            phrase = _phrase(raw)
            if phrase:
                terms.append(f"{FTS_COLUMNS[name]} : {phrase}")
        else:
            # plain text (a leading "-" or an unknown "word:" prefix is just punctuation)
            phrase = _phrase(f"{name}:{raw}" if name else raw)
            if phrase:
                terms.append(phrase)
    parsed.fts = " ".join(terms) or None
    return parsed


def search_statement(parsed: ParsedQuery, limit: int) -> Any:
    """SELECT over tracks for a parsed query: ranked when it has text, by path otherwise."""
    fts = text("tracks_fts MATCH :m").bindparams(m=parsed.fts) if parsed.fts else None
    if fts is not None:
        from overture.library.queries import _fts  # the FTS table construct

        stmt = (
            select(Track)
            .join(_fts, _fts.c.rowid == Track.id)
            .where(fts, *parsed.filters)
            .order_by(_fts.c.rank)
        )
    else:
        stmt = select(Track).where(*parsed.filters).order_by(Track.path)
    return stmt.limit(limit)
