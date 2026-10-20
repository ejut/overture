"""Rename (and optionally move) files from their tags using a template.

    {track:02} - {title}                              stays in the file's folder
    {albumartist|artist|Unknown}/{album} ({year})/{disc:02}-{track:02} {title}
                                                       moves into folders under the library root

When moving, the folders can be given separately (`folder`, e.g. `{albumartist|artist}/{album}`);
they are put in front of the file name template.

A placeholder is `{name}`, `{a|b|literal}` (first non-empty wins, a name that is not a field is a
literal) or `{name:02}` (zero-pad numbers to a width). The extension is kept automatically.
Folders are only built from the template's own slashes; a "/" inside a tag value is replaced, so
a title can never create directories or escape the library.
"""

import os
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from overture.domain.models import TrackTags
from overture.domain.normalize import effective_album_artist
from overture.ops import OpContext, OpError, OpResult, OpTrack
from overture.tagio.registry import SUPPORTED_EXTENSIONS

_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_COMPONENT_BYTES = 200  # most filesystems cap a name at 255 bytes; leave room for the extension

FIELDS = (
    "title",
    "artist",
    "artists",
    "album",
    "albumartist",
    "year",
    "date",
    "genre",
    "track",
    "disc",
    "tracktotal",
    "disctotal",
)


def _value(name: str, tags: dict[str, Any]) -> str | int | None:
    t = TrackTags(**tags)

    def first(items: list[str]) -> str | None:
        return items[0] if items else None

    values: dict[str, str | int | None] = {
        "title": t.title,
        "artist": first(t.artists),
        "artists": ", ".join(t.artists) or None,
        "album": t.album,
        "albumartist": effective_album_artist(t) or None,
        "year": t.date[:4] if t.date else None,
        "date": t.date,
        "genre": first(t.genres),
        "track": t.track_number,
        "disc": t.disc_number,
        "tracktotal": t.track_total,
        "disctotal": t.disc_total,
    }
    return values[name]


def clean_component(text: str) -> str:
    """Make `text` safe as one path component on common filesystems."""
    text = unicodedata.normalize("NFC", _FORBIDDEN.sub("_", text))
    text = " ".join(text.split()).strip(" .")
    while len(text.encode()) > _MAX_COMPONENT_BYTES:
        text = text[:-1]
    return text.rstrip(" .") or "_"


def render(template: str, tags: dict[str, Any]) -> str:
    """Fill the placeholders of one path component."""

    def fill(match: re.Match[str]) -> str:
        spec: str = match.group(1)
        width = 0
        head, _, tail = spec.rpartition(":")
        if head and tail.isdigit():
            spec, width = head, int(tail)
        alternatives = spec.split("|")
        for i, alt in enumerate(alternatives):
            if alt in FIELDS:
                value = _value(alt, tags)
                if value not in (None, ""):
                    return str(value).zfill(width) if isinstance(value, int) else str(value)
            elif i == len(alternatives) - 1:
                return alt  # a literal fallback
        return ""

    return _PLACEHOLDER.sub(fill, template)


def validate_template(template: str, *, move: bool) -> list[str]:
    parts = template.split("/")
    if not move and len(parts) > 1:
        raise OpError("the template contains '/': enable moving into folders or remove it")
    if not template.strip() or any(not p.strip() for p in parts):
        raise OpError("the template has an empty path component")
    if any(p.strip() in (".", "..") for p in parts):
        raise OpError("'.' and '..' are not allowed in the template")
    for placeholder in _PLACEHOLDER.findall(template):
        if not placeholder.strip():
            raise OpError("empty placeholder {}")
        spec = (
            placeholder.rpartition(":")[0]
            if placeholder.rpartition(":")[2].isdigit()
            else placeholder
        )
        for alt in spec.split("|")[:-1]:
            if alt not in FIELDS:
                raise OpError(
                    f"unknown field {alt!r} in {{{placeholder}}}; fields: {', '.join(FIELDS)}"
                )
    if "{" not in template:
        raise OpError("the template needs at least one {placeholder}")
    return parts


def _companions(folder: str) -> list[str] | None:
    """Plain files that travel with an album (cover.jpg, .cue, .log...), or None if the folder
    holds subfolders (then it is not a simple album folder and we leave it alone)."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return None
    if any(e.is_dir() for e in entries):
        return None
    return sorted(
        e.name
        for e in entries
        if e.is_file()
        and not e.name.startswith(".")
        and os.path.splitext(e.name)[1].lower() not in SUPPORTED_EXTENSIONS
    )


def rename_from_tags(
    tracks: list[OpTrack],
    *,
    template: str,
    move: bool = False,
    folder: str = "",
    companions: bool = True,
    exists: Callable[[str], bool] = os.path.lexists,
    context: OpContext | None = None,
) -> OpResult:
    if move and folder.strip("/ "):
        template = f"{folder.strip('/ ')}/{template}"
    parts = validate_template(template, move=move)
    result = OpResult()
    claimed: dict[str, str] = {}  # destination -> source that claimed it
    for t in tracks:
        src = Path(t.path)
        names = [clean_component(render(p, t.tags)) for p in parts]
        names[-1] = clean_component(render(parts[-1], t.tags))[:_MAX_COMPONENT_BYTES] + src.suffix
        base = Path(t.root) if (move and t.root) else src.parent
        dest = str(base.joinpath(*names))
        if dest == t.path:
            continue
        if dest in claimed:
            result.skipped.append((t.path, f"same target as {claimed[dest]}"))
            continue
        if exists(dest) and not _same_file(t.path, dest):
            result.skipped.append((t.path, f"target already exists: {dest}"))
            continue
        claimed[dest] = t.path
        result.renames[t.path] = dest
    if move and companions and context is not None:
        _move_companions(tracks, result, claimed, exists, context)
    return result


def _move_companions(
    tracks: list[OpTrack],
    result: OpResult,
    claimed: dict[str, str],
    exists: Callable[[str], bool],
    context: OpContext,
) -> None:
    """When every audio file of a folder moves to one new folder, take its cover.jpg & co along."""
    by_folder: dict[str, list[OpTrack]] = {}
    for t in tracks:
        by_folder.setdefault(os.path.dirname(t.path), []).append(t)
    for folder, members in by_folder.items():
        if context.audio_counts.get(folder) != len(members):
            continue  # some audio files stay behind (or are not part of this operation)
        targets = {
            os.path.dirname(result.renames[t.path]) for t in members if t.path in result.renames
        }
        if len(targets) != 1 or len(result.renames) == 0:
            continue
        if any(t.path not in result.renames for t in members):
            continue
        (target_dir,) = targets
        files = _companions(folder)
        if not files:
            continue
        for name in files:
            src, dest = os.path.join(folder, name), os.path.join(target_dir, name)
            if dest in claimed or (exists(dest) and not _same_file(src, dest)):
                result.skipped.append((src, f"target already exists: {dest}"))
                continue
            claimed[dest] = src
            result.renames[src] = dest


def _same_file(a: str, b: str) -> bool:
    try:
        # also true for a case-only rename on a case-insensitive filesystem
        return bool(os.path.samefile(a, b))
    except OSError:
        return False
