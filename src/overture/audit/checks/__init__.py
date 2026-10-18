"""One module per library health check.

A check sees every track exactly once through `observe` (so a full audit is a single pass
over the index, however many checks run) and may emit findings immediately or collect
state and emit them from `finish`. Findings can carry a `fix`: per-track tag changes that
the UI stages as an ordinary changeset, so nothing is ever written without a review.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ("error", "warning", "info")

# Placeholders a fix may use as the value of `cover`; resolved when the fix is staged, because
# the index knows image hashes but not the images (see audit/fixes.py).
FOLDER_IMAGE = "@folder"  # cover.jpg, folder.jpg... in the track's folder
FROM_TRACK = "@from:"  # "@from:<track id>": the cover embedded in that track


@dataclass(frozen=True)
class Row:
    """What a check may know about a track: the index row, not the file."""

    id: int
    path: str
    folder: str
    album_key: str
    artist_key: str
    tags: dict[str, Any]


@dataclass
class Finding:
    check: str
    severity: str
    message: str
    fingerprint: str  # stable across runs, so a dismissal survives re-auditing
    track_ids: list[int]
    # [{"track_id": 1, "set": {...}, "clear": [...]}] or None when no safe automatic fix exists
    fix: list[dict[str, Any]] | None = None


@dataclass
class CheckInfo:
    name: str
    title: str
    description: str = ""
    fixable: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


class Check:
    """Base class. `name` is the stable id stored with findings."""

    name: str = ""
    title: str = ""
    description: str = ""
    fixable: bool = False

    def observe(self, row: Row) -> Iterable[Finding]:
        return ()

    def finish(self) -> Iterable[Finding]:
        return ()


def majority(values: list[Any]) -> tuple[Any, bool]:
    """Most common value and whether it is a clear winner (strictly ahead of the runner-up)."""
    counts: dict[Any, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
    clear = len(ranked) == 1 or ranked[0][1] > ranked[1][1]
    return ranked[0][0], clear
