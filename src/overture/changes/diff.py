"""Per-field tag diffs."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FieldDiff:
    field: str
    old: Any
    new: Any


def norm(value: Any) -> Any:
    """Empty lists and None both mean "no value"."""
    return None if value == [] else value


def changed_fields(current: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The subset of `changes` ({field: new value, None = remove}) that differs from `current`."""
    return {f: v for f, v in changes.items() if norm(current.get(f)) != norm(v)}


def diff(before: dict[str, Any], patch: dict[str, Any]) -> list[FieldDiff]:
    return [FieldDiff(f, norm(before.get(f)), norm(patch[f])) for f in patch]
