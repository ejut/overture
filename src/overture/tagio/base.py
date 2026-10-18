"""Tag handler interface. All audio-file access goes through implementations of this."""

from pathlib import Path
from typing import Protocol

from overture.domain.models import TagPatch, TrackTags


class TagHandler(Protocol):
    extensions: tuple[str, ...]

    def read(self, path: Path) -> TrackTags: ...

    def write(self, path: Path, patch: TagPatch) -> None: ...
