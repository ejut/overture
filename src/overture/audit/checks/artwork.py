"""Cover art problems, judged from the cover hash kept in the index."""

from collections import defaultdict
from collections.abc import Iterable

from overture.audit.checks import FOLDER_IMAGE, FROM_TRACK, Check, Finding, Row


class MissingCover(Check):
    name = "missing_cover"
    title = "Missing cover art"
    description = (
        "Tracks with no embedded cover image. Fix: embed cover.jpg / folder.jpg (or the folder's "
        "only image) from the track's folder; tracks whose folder has no such image are skipped."
    )
    fixable = True

    def observe(self, row: Row) -> Iterable[Finding]:
        if not row.tags.get("cover"):
            yield Finding(
                self.name,
                "info",
                "No embedded cover",
                f"missing_cover:{row.id}",
                [row.id],
                [{"track_id": row.id, "set": {"cover": FOLDER_IMAGE}, "clear": []}],
            )


class CoverMismatch(Check):
    name = "cover_mismatch"
    title = "Inconsistent covers"
    description = (
        "Tracks of one album that embed different images, or only some of them have one. "
        "Fix: copy the most common cover to the others."
    )
    fixable = True

    def __init__(self) -> None:
        self._albums: dict[str, dict[str | None, list[int]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self._names: dict[str, str] = {}

    def observe(self, row: Row) -> Iterable[Finding]:
        self._albums[row.album_key][row.tags.get("cover")].append(row.id)
        self._names.setdefault(row.album_key, row.tags.get("album") or row.album_key)
        return ()

    def finish(self) -> Iterable[Finding]:
        for album_key, by_cover in self._albums.items():
            if len(by_cover) < 2:
                continue
            with_art = {c: ids for c, ids in by_cover.items() if c}
            without = by_cover.get(None, [])
            parts = [f"{len(ids)} with one image" for ids in with_art.values()]
            if without:
                parts.append(f"{len(without)} with none")

            fix = None
            ranked = sorted(with_art.items(), key=lambda kv: -len(kv[1]))
            if ranked and (len(ranked) == 1 or len(ranked[0][1]) > len(ranked[1][1])):
                winner, winner_ids = ranked[0]
                fix = [
                    {"track_id": i, "set": {"cover": f"{FROM_TRACK}{winner_ids[0]}"}, "clear": []}
                    for cover, ids in sorted(by_cover.items(), key=lambda kv: str(kv[0]))
                    if cover != winner
                    for i in sorted(ids)
                ]
            yield Finding(
                self.name,
                "warning",
                f"Album {self._names[album_key]!r}: {', '.join(parts)}",
                f"cover_mismatch:{album_key}",
                sorted(i for ids in by_cover.values() for i in ids),
                fix,
            )
