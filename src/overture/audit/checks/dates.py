"""Dates that are not ISO 8601 (YYYY, YYYY-MM or YYYY-MM-DD)."""

import re
from collections.abc import Iterable

from overture.audit.checks import Check, Finding, Row

_ISO = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")
_LOOSE = re.compile(r"(\d{4})[./\-](\d{1,2})(?:[./\-](\d{1,2}))?")


def suggest(date: str) -> str | None:
    m = _LOOSE.fullmatch(date.strip())
    if not m:
        return None
    year, month, day = m.group(1), int(m.group(2)), m.group(3)
    if not 1 <= month <= 12:
        return None
    if day is None:
        return f"{year}-{month:02d}"
    return f"{year}-{month:02d}-{int(day):02d}" if 1 <= int(day) <= 31 else None


class InvalidDate(Check):
    name = "invalid_date"
    title = "Malformed date"
    description = (
        "Dates that are not YYYY, YYYY-MM or YYYY-MM-DD. Fix offered for simple separators."
    )
    fixable = True

    def observe(self, row: Row) -> Iterable[Finding]:
        date = row.tags.get("date")
        if not date or _ISO.fullmatch(date):
            return
        fixed = suggest(date)
        yield Finding(
            self.name,
            "warning",
            f"Date {date!r} is not ISO 8601" + (f" (suggest {fixed})" if fixed else ""),
            f"invalid_date:{row.id}",
            [row.id],
            [{"track_id": row.id, "set": {"date": fixed}, "clear": []}] if fixed else None,
        )
