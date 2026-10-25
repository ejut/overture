"""Canonical tag fields and validation rules."""

import re
import uuid
from typing import Any

from overture.domain.models import TagPatch, TrackTags

FIELDS: tuple[str, ...] = tuple(TrackTags.model_fields)
LIST_FIELDS = frozenset(n for n, f in TrackTags.model_fields.items() if f.annotation == list[str])
INT_FIELDS = frozenset({"track_number", "track_total", "disc_number", "disc_total"})
MBID_FIELDS = frozenset({"musicbrainz_recordingid", "musicbrainz_albumid"})

ID3_VERSIONS = ("2.3", "2.4")
_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")


class PatchError(ValueError):
    """The patch references an unknown field or carries an invalid value."""


def _coerce_value(field: str, value: Any) -> Any:
    """Normalize one value. Returns None when it means "no value"."""
    if field in LIST_FIELDS:
        items = [value] if isinstance(value, str) else list(value or [])
        if not all(isinstance(i, str) for i in items):
            raise PatchError(f"{field}: expected strings")
        return [s for s in (i.strip() for i in items) if s] or None

    if value is None:
        return None
    if field == "compilation":
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("", "0", "false", "no"):
                return None
            if text not in ("1", "true", "yes"):
                raise PatchError("compilation: expected yes or no")
            return True
        if not isinstance(value, bool | int):
            raise PatchError("compilation: expected yes or no")
        return True if value else None
    if field in INT_FIELDS:
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise PatchError(f"{field}: expected an integer")
        try:
            number = int(value)
        except ValueError:
            raise PatchError(f"{field}: expected an integer, got {value!r}") from None
        if number < 0:
            raise PatchError(f"{field}: must not be negative")
        return number

    if not isinstance(value, str):
        raise PatchError(f"{field}: expected a string")
    text = value.strip()
    if not text:
        return None
    if field == "date" and not _DATE_RE.match(text):
        raise PatchError(f"date: expected YYYY, YYYY-MM or YYYY-MM-DD, got {text!r}")
    if field == "id3_version" and text not in ID3_VERSIONS:
        raise PatchError("id3_version: expected 2.3 or 2.4")
    if field == "cover":
        text = text.lower()
        if not _SHA1_RE.match(text):
            raise PatchError("cover: expected the id of an uploaded image (40 hex characters)")
        return text
    if field in MBID_FIELDS:
        try:
            return str(uuid.UUID(text))
        except ValueError:
            raise PatchError(f"{field}: not a valid UUID: {text!r}") from None
    return text


def coerce_patch(patch: TagPatch) -> dict[str, Any]:
    """Validate a patch into {field: normalized value}, with None meaning "remove the tag"."""
    unknown = (set(patch.set) | set(patch.clear)) - set(FIELDS)
    if unknown:
        raise PatchError(f"unknown field(s): {', '.join(sorted(unknown))}")
    both = set(patch.set) & set(patch.clear)
    if both:
        raise PatchError(f"field(s) both set and cleared: {', '.join(sorted(both))}")

    changes = {field: _coerce_value(field, value) for field, value in patch.set.items()}
    changes.update(dict.fromkeys(patch.clear))
    return changes
