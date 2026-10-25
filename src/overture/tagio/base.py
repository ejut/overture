"""Tag handler interface. All audio-file access goes through implementations of this."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar

from overture.artwork.store import get_store, sniff_mime
from overture.domain.models import TagPatch, TrackTags
from overture.domain.schema import coerce_patch
from overture.tagio.atomic import atomic_replace


class TagError(Exception):
    """Base class for tag I/O failures."""


class UnsupportedFormatError(TagError):
    pass


class TagWriteError(TagError):
    """A write failed or did not verify; the original file is untouched."""


def _empty(value: Any) -> bool:
    return value is None or value == []


class BaseHandler(ABC):
    """Shared write workflow: validate, copy, edit the copy, verify, atomically replace."""

    extensions: ClassVar[tuple[str, ...]]
    has_id3: ClassVar[bool] = False  # ID3 tags: `id3_version` can be read and changed

    @abstractmethod
    def read(self, path: Path) -> TrackTags: ...

    @abstractmethod
    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        """The front cover as (image bytes, MIME type), if the file has one."""

    @staticmethod
    def _cover_bytes(sha: str) -> tuple[bytes, str]:
        """The image an edit refers to, from the artwork store."""
        data = get_store().get(sha)
        if data is None:
            raise TagWriteError(f"cover {sha} is not in the artwork store")
        return data, sniff_mime(data)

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
        return {f: changes[f] if f in changes else getattr(current, f) for f in self.NUMBER_FIELDS}

    def _matches(self, path: Path, field: str, expected: Any, actual: Any) -> bool:
        return (_empty(expected) and _empty(actual)) or expected == actual

    def write(self, path: Path, patch: TagPatch) -> None:
        changes = coerce_patch(patch)
        if not changes:
            return
        if "id3_version" in changes and (not self.has_id3 or changes["id3_version"] is None):
            raise TagWriteError(f"{path}: only an ID3 tag has a version, and it cannot be removed")
        if "cover" in changes:
            # Keep the image being replaced or removed, so the edit can be undone.
            old = self.read_cover(path)
            if old:
                get_store().put(old[0])
        with atomic_replace(path) as tmp:
            self._apply(tmp, changes)
            written = self.read(tmp)
            for field, expected in changes.items():
                actual = getattr(written, field)
                if not self._matches(tmp, field, expected, actual):
                    raise TagWriteError(
                        f"{path}: {field} did not round-trip (wrote {expected!r}, read {actual!r})"
                    )
