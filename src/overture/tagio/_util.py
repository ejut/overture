"""Small parsing helpers shared by tag handlers."""

import re

_INT_RE = re.compile(r"\s*(\d+)")


def parse_int(text: str | None) -> int | None:
    """Leading integer of `text` ("03" -> 3, "7/12" -> 7), or None."""
    match = _INT_RE.match(text or "")
    return int(match.group(1)) if match else None


def parse_pair(text: str | None) -> tuple[int | None, int | None]:
    """Parse "number" or "number/total" into (number, total)."""
    if not text:
        return None, None
    number, _, total = text.partition("/")
    return parse_int(number), parse_int(total)
