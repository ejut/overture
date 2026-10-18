"""Tags from file names, and text case conversion."""

import re
from pathlib import Path
from typing import Any

from overture.domain.schema import LIST_FIELDS
from overture.ops import OpError, OpResult, OpTrack, patch

# placeholder -> (tag field, kind)
PLACEHOLDERS: dict[str, tuple[str, str]] = {
    "title": ("title", "text"),
    "artist": ("artists", "list"),
    "album": ("album", "text"),
    "album_artist": ("album_artists", "list"),
    "track": ("track_number", "int"),
    "disc": ("disc_number", "int"),
    "year": ("date", "text"),
    "genre": ("genres", "list"),
    "skip": ("", "skip"),
}
_TOKEN = re.compile(r"\{(\w+)\}")


def compile_pattern(pattern: str) -> tuple[re.Pattern[str], list[str]]:
    """'{track} - {artist} - {title}' -> (regex, ordered placeholder names)."""
    names: list[str] = []
    out = []
    last = 0
    for m in _TOKEN.finditer(pattern):
        out.append(re.escape(pattern[last : m.start()]))
        name = m.group(1)
        if name not in PLACEHOLDERS:
            raise OpError(f"unknown placeholder {{{name}}}; use: {', '.join(PLACEHOLDERS)}")
        kind = PLACEHOLDERS[name][1]
        out.append(r"(\d+)" if kind == "int" else r"(.+?)")
        names.append(name)
        last = m.end()
    out.append(re.escape(pattern[last:]))
    if not names:
        raise OpError("the pattern needs at least one placeholder, e.g. {track} - {title}")
    if len({n for n in names if n != "skip"}) != len([n for n in names if n != "skip"]):
        raise OpError("each placeholder may appear only once")
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE), names


def from_filename(tracks: list[OpTrack], *, pattern: str, use_folder: bool = False) -> OpResult:
    """Fill tags from file names. With use_folder the pattern is matched against
    'folder/filename' (the parent directory name, a slash, then the name without extension)."""
    rx, names = compile_pattern(pattern)
    result = OpResult()
    for t in tracks:
        p = Path(t.path)
        subject = f"{p.parent.name}/{p.stem}" if use_folder else p.stem
        m = rx.match(subject)
        if not m:
            result.skipped.append((t.path, f"name does not match {pattern!r}"))
            continue
        values: dict[str, Any] = {}
        for name, raw in zip(names, m.groups(), strict=True):
            tag, kind = PLACEHOLDERS[name]
            if kind == "skip":
                continue
            text = raw.strip()
            values[tag] = int(text) if kind == "int" else ([text] if kind == "list" else text)
        if values:
            result.patches.append(patch(t, values))
    return result


_SMALL = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "but",
    "by",
    "for",
    "in",
    "of",
    "on",
    "or",
    "the",
    "to",
    "vs",
    "with",
}
STYLES = ("lower", "upper", "title", "sentence")
CASE_FIELDS = ("title", "artists", "album", "album_artists", "genres")


def _title_case(text: str) -> str:
    words = text.split(" ")
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if i not in (0, len(words) - 1) and lw in _SMALL:
            out.append(lw)
        else:
            out.append(
                re.sub(r"[^\W\d_]+", lambda m: m.group(0).capitalize(), lw, count=1) if lw else lw
            )
    return " ".join(out)


def _sentence_case(text: str) -> str:
    low = text.lower()
    return low[:1].upper() + low[1:]


def change_case(tracks: list[OpTrack], *, fields: list[str], style: str) -> OpResult:
    if style not in STYLES:
        raise OpError(f"style must be one of: {', '.join(STYLES)}")
    bad = [f for f in fields if f not in CASE_FIELDS]
    if bad or not fields:
        raise OpError(f"fields must be chosen from: {', '.join(CASE_FIELDS)}")
    convert = {
        "lower": str.lower,
        "upper": str.upper,
        "title": _title_case,
        "sentence": _sentence_case,
    }[style]
    result = OpResult()
    for t in tracks:
        values: dict[str, Any] = {}
        for f in fields:
            current = t.tags.get(f)
            if not current:
                continue
            new = [convert(v) for v in current] if f in LIST_FIELDS else convert(current)
            if new != current:
                values[f] = new
        if values:
            result.patches.append(patch(t, values))
    return result
