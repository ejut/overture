"""One name, several spellings: "Beyoncé" / "Beyonce" / "BEYONCÉ", "Hip-Hop" / "Hip Hop"."""

from collections import defaultdict
from collections.abc import Iterable

from overture.audit.checks import Check, Finding, Row, majority
from overture.domain.normalize import normalize_key


class _Spelling(Check):
    """Values of the given list fields that differ only by case, accents or punctuation."""

    fields: tuple[str, ...] = ()
    noun = "Name"
    description = (
        "Names that differ only by case, accents or punctuation. Fix: use the most common spelling."
    )
    fixable = True

    def __init__(self) -> None:
        # key -> spelling -> [(track id, field)]
        self._seen: dict[str, dict[str, list[tuple[int, str]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self._lists: dict[tuple[int, str], list[str]] = {}

    def observe(self, row: Row) -> Iterable[Finding]:
        for fld in self.fields:
            names = row.tags.get(fld) or []
            for name in names:
                key = normalize_key(name)
                if key:
                    self._seen[key][name].append((row.id, fld))
            if names:
                self._lists[(row.id, fld)] = list(names)
        return ()

    def finish(self) -> Iterable[Finding]:
        for key, spellings in self._seen.items():
            if len(spellings) < 2:
                continue
            counts = {name: len(uses) for name, uses in spellings.items()}
            best, clear = majority([n for n, uses in spellings.items() for _ in uses])
            summary = ", ".join(
                f"{n!r} ({c})" for n, c in sorted(counts.items(), key=lambda kv: -kv[1])
            )
            changes: dict[int, dict[str, list[str]]] = defaultdict(dict)
            if clear:
                for name, uses in spellings.items():
                    if name == best:
                        continue
                    for track_id, fld in uses:
                        current = changes[track_id].get(fld) or self._lists[(track_id, fld)]
                        changes[track_id][fld] = [best if n == name else n for n in current]
            ids = sorted({t for uses in spellings.values() for t, _ in uses})
            yield Finding(
                self.name,
                "warning",
                f"{self.noun} spelled {len(spellings)} ways: {summary}",
                f"{self.name}:{key}",
                sorted(changes) if clear else ids,
                [{"track_id": t, "set": s, "clear": []} for t, s in sorted(changes.items())]
                if clear
                else None,
            )


class ArtistSpelling(_Spelling):
    name = "artist_spelling"
    title = "Inconsistent artist names"
    description = (
        "Artist names that differ only by case, accents or punctuation. "
        "Fix: use the most common spelling."
    )
    fields = ("artists", "album_artists")
    noun = "Artist"


class GenreSpelling(_Spelling):
    name = "genre_spelling"
    title = "Inconsistent genres"
    description = (
        "Genres that differ only by case or punctuation (Hip-Hop / Hip Hop). "
        "Fix: use the most common spelling."
    )
    fields = ("genres",)
    noun = "Genre"
