"""Repeated or odd whitespace in text tags.

The tag readers already strip leading and trailing spaces, so what survives into the index
is mostly doubled spaces and tabs inside a value; trimming is still handled for safety."""

from collections.abc import Iterable
from typing import Any

from overture.audit.checks import Check, Finding, Row
from overture.domain.schema import FIELDS, LIST_FIELDS


def tidy(text: str) -> str:
    return " ".join(text.split())


class Whitespace(Check):
    name = "whitespace"
    title = "Stray whitespace"
    description = "Tags containing repeated spaces or tabs. Fix: collapse to single spaces."
    fixable = True

    def observe(self, row: Row) -> Iterable[Finding]:
        fix: dict[str, Any] = {}
        for name in FIELDS:
            value = row.tags.get(name)
            if name in LIST_FIELDS and value:
                cleaned = [tidy(v) for v in value]
                if cleaned != value:
                    fix[name] = [v for v in cleaned if v]
            elif isinstance(value, str) and value != tidy(value):
                fix[name] = tidy(value)
        if fix:
            yield Finding(
                self.name,
                "warning",
                f"Extra whitespace in {', '.join(fix)}",
                f"whitespace:{row.id}",
                [row.id],
                [{"track_id": row.id, "set": fix, "clear": [n for n, v in fix.items() if not v]}],
            )
