"""Tracks lacking a basic tag."""

from collections.abc import Iterable

from overture.audit.checks import Check, Finding, Row


class MissingField(Check):
    def __init__(self, field: str, severity: str, label: str) -> None:
        self._field = field
        self._severity = severity
        self._label = label
        self.name = f"missing_{label.replace(' ', '_')}"
        self.title = f"Missing {label}"
        self.description = f"Tracks with no {label} tag."

    def observe(self, row: Row) -> Iterable[Finding]:
        if row.tags.get(self._field) in (None, "", []):
            yield Finding(
                self.name,
                self._severity,
                f"No {self._label}",
                f"{self.name}:{row.id}",
                [row.id],
            )


def missing_checks() -> list[Check]:
    return [
        MissingField("title", "error", "title"),
        MissingField("artists", "error", "artist"),
        MissingField("album", "warning", "album"),
        MissingField("track_number", "warning", "track number"),
        MissingField("date", "info", "date"),
        MissingField("genres", "info", "genre"),
    ]
