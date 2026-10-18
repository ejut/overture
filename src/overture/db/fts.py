"""FTS5 query building. The table and its sync triggers are created by migration 0001."""

import re

_TOKEN = re.compile(r"\w+")


def match_expression(query: str) -> str | None:
    """Turn free user text into a safe FTS5 query: every word is a quoted prefix term (AND)."""
    tokens = _TOKEN.findall(query)
    return " ".join(f'"{t}"*' for t in tokens) or None
