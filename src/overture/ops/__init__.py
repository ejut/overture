"""Batch operations: each turns tracks plus parameters into tag patches (never writes files).

The patches are staged as a changeset like any other edit, so every operation gets the same
preview, conflict check, apply and undo for free.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from overture.domain.models import TagPatch


class OpError(ValueError):
    """The parameters are invalid (bad regex, unknown field, ...)."""


@dataclass(frozen=True)
class OpTrack:
    """What an operation may know about a track."""

    id: int
    path: str
    album_key: str
    tags: dict[str, Any]


@dataclass
class OpResult:
    patches: list[TagPatch] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (path, why)


def patch(
    track: OpTrack, set_: dict[str, Any] | None = None, clear: list[str] | None = None
) -> TagPatch:
    return TagPatch(path=Path(track.path), set=set_ or {}, clear=clear or [])
