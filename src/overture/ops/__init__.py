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
    root: str = ""  # the library root the file lives under


@dataclass(frozen=True)
class OpContext:
    """Facts about the library that an operation cannot get from the tracks it was given."""

    # folder -> how many audio files the index has in it (selected or not)
    audio_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class OpResult:
    patches: list[TagPatch] = field(default_factory=list)
    renames: dict[str, str] = field(default_factory=dict)  # current path -> new path
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (path, why)


def patch(
    track: OpTrack, set_: dict[str, Any] | None = None, clear: list[str] | None = None
) -> TagPatch:
    return TagPatch(path=Path(track.path), set=set_ or {}, clear=clear or [])
