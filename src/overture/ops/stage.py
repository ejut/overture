"""Run a batch operation on tracks from the index and stage the result as a changeset."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.changes import engine as changes
from overture.db.tables import Track
from overture.ops import OpError, OpResult, OpTrack
from overture.ops.find_replace import find_replace
from overture.ops.renumber import renumber
from overture.ops.templates import change_case, from_filename

MAX_TRACKS = 20_000

OPERATIONS: dict[str, tuple[str, Callable[..., OpResult]]] = {
    "find_replace": ("Find and replace", find_replace),
    "renumber": ("Renumber tracks", renumber),
    "from_filename": ("Tags from file names", from_filename),
    "change_case": ("Change case", change_case),
}


class NothingToDoError(changes.ChangesetError):
    """The operation would not change any tag."""


@dataclass
class StagedOp:
    changeset_id: int
    patches: int
    skipped: list[tuple[str, str]] = field(default_factory=list)


def load_tracks(engine: Engine, ids: Sequence[int]) -> list[OpTrack]:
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
            rows += [OpTrack(r.id, r.path, r.album_key, r.tags) for r in conn.execute(chunk)]
    return sorted(rows, key=lambda t: t.id)


def stage_operation(
    engine: Engine,
    roots: Sequence[Path],
    name: str,
    ids: Sequence[int],
    params: dict[str, Any],
) -> StagedOp:
    if name not in OPERATIONS:
        raise OpError(f"unknown operation {name!r}; choose from {', '.join(OPERATIONS)}")
    title, fn = OPERATIONS[name]
    tracks = load_tracks(engine, ids)
    try:
        result = fn(tracks, **params)
    except TypeError as exc:
        raise OpError(f"bad parameters for {name}: {exc}") from exc
    if not result.patches:
        reason = f" ({len(result.skipped)} files skipped)" if result.skipped else ""
        raise NothingToDoError(f"{title} would not change anything{reason}")
    cs = changes.stage(
        engine, result.patches, roots, label=f"{title} ({len(result.patches)} tracks)"
    )
    return StagedOp(cs, len(result.patches), result.skipped)
