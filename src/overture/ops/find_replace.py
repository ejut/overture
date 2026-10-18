"""Find and replace inside text tags."""

import re
from typing import Any

from overture.domain.schema import LIST_FIELDS
from overture.ops import OpError, OpResult, OpTrack, patch

# Free-text fields. Identifiers, numbers and the cover are edited through their own controls.
TEXT_FIELDS = ("title", "artists", "album", "album_artists", "genres", "date")


def find_replace(
    tracks: list[OpTrack],
    *,
    field: str,
    find: str,
    replace: str = "",
    regex: bool = False,
    case_sensitive: bool = False,
    whole_value: bool = False,
) -> OpResult:
    if field not in TEXT_FIELDS:
        raise OpError(f"field must be one of: {', '.join(TEXT_FIELDS)}")
    if not find:
        raise OpError("nothing to find")
    pattern = find if regex else re.escape(find)
    if whole_value:
        pattern = f"^(?:{pattern})$"
    try:
        rx = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
    except re.error as exc:
        raise OpError(f"invalid pattern: {exc}") from exc
    # A plain replacement string must not be read as backreferences.
    repl: Any = replace if regex else (lambda _m: replace)

    def sub(text: str) -> str:
        try:
            return rx.sub(repl, text)
        except (re.error, IndexError) as exc:
            raise OpError(f"invalid replacement: {exc}") from exc

    result = OpResult()
    for t in tracks:
        current = t.tags.get(field)
        if not current:
            continue
        new: Any = [sub(v) for v in current] if field in LIST_FIELDS else sub(current)
        if new != current:
            result.patches.append(
                patch(
                    t,
                    {field: new} if new not in ("", []) else None,
                    [field] if new in ("", []) else None,
                )
            )
    return result
