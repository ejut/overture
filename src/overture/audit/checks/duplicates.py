"""The same recording present more than once on the same album."""

from collections import defaultdict
from collections.abc import Iterable

from overture.audit.checks import Check, Finding, Row
from overture.domain.normalize import normalize_key


class Duplicates(Check):
    name = "duplicates"
    title = "Duplicate tracks"
    description = "Several files with the same artist, title and album."

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str, str], list[int]] = defaultdict(list)
        self._label: dict[tuple[str, str, str], str] = {}

    def observe(self, row: Row) -> Iterable[Finding]:
        title = normalize_key(row.tags.get("title") or "")
        if title:
            key = (row.artist_key, title, row.album_key)
            self._groups[key].append(row.id)
            self._label.setdefault(key, row.tags.get("title") or "")
        return ()

    def finish(self) -> Iterable[Finding]:
        for key, ids in self._groups.items():
            if len(ids) > 1:
                yield Finding(
                    self.name,
                    "warning",
                    f"{len(ids)} copies of {self._label[key]!r}",
                    f"duplicates:{'|'.join(key)}",
                    ids,
                )
