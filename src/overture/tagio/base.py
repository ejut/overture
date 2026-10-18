"""Tag handler interface. All audio-file access goes through implementations of this."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar, Protocol

from overture.domain.models import TagPatch, TrackTags
from overture.domain.schema import coerce_patch
from overture.tagio.atomic import atomic_replace


class TagError(Exception):
    """Base class for tag I/O failures."""


class UnsupportedFormatError(TagError):
    pass


class TagWriteError(TagError):
    """A write failed or did not verify; the original file is untouched."""


class TagHandler(Protocol):
    extensions: tuple[str, ...]

    def read(self, path: Path) -> TrackTags: ...

    def write(self, path: Path, patch: TagPatch) -> None: ...


def _empty(value: Any) -> bool:
    return value is None or value == []


class BaseHandler(ABC):
    """Shared write workflow: validate, copy, edit the copy, verify, atomically replace."""

    extensions: ClassVar[tuple[str, ...]]

    @abstractmethod
    def read(self, path: Path) -> TrackTags: ...

    @abstractmethod
    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        """Edit `path` in place. Must leave tags not named in `changes` untouched."""

    NUMBER_FIELDS: ClassVar[tuple[str, ...]] = (
        "track_number",
        "track_total",
        "disc_number",
        "disc_total",
    )

    def _merged_numbers(self, path: Path, changes: dict[str, Any]) -> dict[str, int | None]:
        """Current track/disc numbers with `changes` applied on top."""
        current = self.read(path)
        return {
            f: changes[f] if f in changes else getattr(current, f) for f in self.NUMBER_FIELDS
        }

    def _matches(self, path: Path, field: str, expected: Any, actual: Any) -> bool:
        return (_empty(expected) and _empty(actual)) or expected == actual

    def write(self, path: Path, patch: TagPatch) -> None:
        changes = coerce_patch(patch)
        if not changes:
            return
        with atomic_replace(path) as tmp:
            self._apply(tmp, changes)
            written = self.read(tmp)
            for field, expected in changes.items():
                actual = getattr(written, field)
                if not self._matches(tmp, field, expected, actual):
                    raise TagWriteError(
                        f"{path}: {field} did not round-trip (wrote {expected!r}, read {actual!r})"
                    )
