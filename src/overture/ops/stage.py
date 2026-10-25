"""Run a batch operation on tracks from the index and stage the result as a changeset."""

import dataclasses
import inspect
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, func, select

from overture.changes import engine as changes
from overture.db.repositories import tracks as tracks_repo
from overture.db.tables import Track
from overture.library.fileinfo import file_info
from overture.library.scanner import track_row
from overture.ops import OpContext, OpError, OpResult, OpTrack
from overture.ops.find_replace import find_replace
from overture.ops.id3_convert import id3_convert
from overture.ops.rename import rename_from_tags
from overture.ops.renumber import renumber
from overture.ops.templates import change_case, from_filename
from overture.tagio.base import TagError, UnsupportedFormatError
from overture.tagio.registry import get_handler, read_tags

MAX_TRACKS = 20_000

OPERATIONS: dict[str, tuple[str, Callable[..., OpResult]]] = {
    "find_replace": ("Find and replace", find_replace),
    "renumber": ("Renumber tracks", renumber),
    "from_filename": ("Tags from file names", from_filename),
    "change_case": ("Change case", change_case),
    "rename_from_tags": ("Rename files from tags", rename_from_tags),
    "id3_convert": ("Convert ID3 version", id3_convert),
}


class NothingToDoError(changes.ChangesetError):
    """The operation would not change any tag."""


@dataclass
class StagedOp:
    changeset_id: int
    patches: int
    skipped: list[tuple[str, str]] = field(default_factory=list)


def _root_of(path: str, roots: Sequence[Path]) -> str:
    for root in roots:
        resolved = str(root.resolve())
        if path == resolved or path.startswith(resolved.rstrip("/") + "/"):
            return resolved
    return ""


def load_tracks(engine: Engine, ids: Sequence[int], roots: Sequence[Path] = ()) -> list[OpTrack]:
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        raise OpError("no tracks selected")
    if len(wanted) > MAX_TRACKS:
        raise OpError(f"too many tracks (max {MAX_TRACKS})")
    rows = []
    with engine.connect() as conn:
        for i in range(0, len(wanted), 500):
            chunk = select(Track.id, Track.path, Track.album_key, Track.tags).where(
                Track.id.in_(wanted[i : i + 500])
            )
            rows += [
                OpTrack(r.id, r.path, r.album_key, r.tags, _root_of(r.path, roots))
                for r in conn.execute(chunk)
            ]
    return sorted(rows, key=lambda t: t.id)


def _context(engine: Engine, tracks: Sequence[OpTrack]) -> OpContext:
    folders = sorted({os.path.dirname(t.path) for t in tracks})
    counts: dict[str, int] = {}
    with engine.connect() as conn:
        for i in range(0, len(folders), 500):
            rows = conn.execute(
                select(Track.folder, func.count())
                .where(Track.folder.in_(folders[i : i + 500]))
                .group_by(Track.folder)
            )
            counts.update({folder: n for folder, n in rows})
    return OpContext(counts)


def _read_id3_versions(engine: Engine, tracks: list[OpTrack]) -> list[OpTrack]:
    """Index rows from before tag versions were recorded do not know theirs: read those files now
    (and record it), so a conversion never works from a guess."""
    out = []
    rows = []
    for t in tracks:
        if "id3_version" in t.tags or not _has_id3(t.path):
            out.append(t)
            continue
        try:
            tags = read_tags(Path(t.path))
            rows.append(track_row(t.path, file_info(os.stat(t.path)), tags))
        except (OSError, TagError):
            out.append(t)
            continue
        out.append(dataclasses.replace(t, tags=tags.model_dump()))
    if rows:
        with engine.begin() as conn:
            tracks_repo.upsert_many(conn, rows)
    return out


def _has_id3(path: str) -> bool:
    try:
        return get_handler(Path(path)).has_id3
    except UnsupportedFormatError:
        return False


def _run(
    engine: Engine, roots: Sequence[Path], name: str, ids: Sequence[int], params: dict[str, Any]
) -> tuple[str, list[OpTrack], OpResult]:
    if name not in OPERATIONS:
        raise OpError(f"unknown operation {name!r}; choose from {', '.join(OPERATIONS)}")
    title, fn = OPERATIONS[name]
    tracks = load_tracks(engine, ids, roots)
    if name == "id3_convert":
        tracks = _read_id3_versions(engine, tracks)
    if "context" in inspect.signature(fn).parameters:
        params = {**params, "context": _context(engine, tracks)}
    try:
        result = fn(tracks, **params)
    except TypeError as exc:
        raise OpError(f"bad parameters for {name}: {exc}") from exc
    return title, tracks, result


@dataclass
class OpPreview:
    patches: int  # tracks that would change
    skipped: list[tuple[str, str]]
    examples: list[dict[str, Any]]  # the first few: path, tag changes, new path if renamed
    more: int  # changed tracks not listed


def preview_operation(
    engine: Engine,
    roots: Sequence[Path],
    name: str,
    ids: Sequence[int],
    params: dict[str, Any],
    limit: int = 40,
) -> OpPreview:
    """What `stage_operation` would do, track by track, without staging anything."""
    _, tracks, result = _run(engine, roots, name, ids, params)
    by_path = {t.path: t for t in tracks}
    patched = {str(p.path): p for p in result.patches}
    paths = sorted(set(patched) | set(result.renames))
    examples: list[dict[str, Any]] = []
    for path in paths[:limit]:
        track = by_path.get(path)
        old = track.tags if track else {}
        patch = patched.get(path)
        diffs = []
        if patch:
            diffs += [
                {"field": k, "old": old.get(k), "new": v}
                for k, v in patch.set.items()
                if old.get(k) != v
            ]
            diffs += [
                {"field": k, "old": old.get(k), "new": None} for k in patch.clear if old.get(k)
            ]
        examples.append({"path": path, "changes": diffs, "rename_to": result.renames.get(path)})
    return OpPreview(len(paths), result.skipped, examples, max(0, len(paths) - limit))


def stage_operation(
    engine: Engine,
    roots: Sequence[Path],
    name: str,
    ids: Sequence[int],
    params: dict[str, Any],
) -> StagedOp:
    title, _, result = _run(engine, roots, name, ids, params)
    if not result.patches and not result.renames:
        reason = f" ({len(result.skipped)} files skipped)" if result.skipped else ""
        raise NothingToDoError(f"{title} would not change anything{reason}")
    count = len(result.patches) + len(set(result.renames) - {str(p.path) for p in result.patches})
    cs = changes.stage(
        engine, result.patches, roots, label=f"{title} ({count} tracks)", renames=result.renames
    )
    return StagedOp(cs, count, result.skipped)
