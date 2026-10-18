"""Detects files modified on disk since a changeset was staged.

Only the fields a changeset touches are compared, so unrelated edits made elsewhere
(say, a different tagger fixing the genre) are not conflicts.
"""

from enum import Enum
from typing import Any

from overture.changes.diff import norm


class State(Enum):
    CLEAN = "clean"  # file still has the expected old values: safe to write
    DONE = "done"  # file already has the target values (e.g. crash after the write)
    CONFLICT = "conflict"  # file matches neither


def _matches(current: dict[str, Any], expected: dict[str, Any]) -> bool:
    return all(norm(current.get(f)) == norm(v) for f, v in expected.items())


def classify(current: dict[str, Any], source: dict[str, Any], target: dict[str, Any]) -> State:
    """Where is the file on its way from `source` values to `target` values?"""
    if _matches(current, target):
        return State.DONE
    if _matches(current, source):
        return State.CLEAN
    return State.CONFLICT


def describe(current: dict[str, Any], source: dict[str, Any]) -> str:
    drifted = [f for f, v in source.items() if norm(current.get(f)) != norm(v)]
    return f"file changed since staging: {', '.join(drifted)}"
