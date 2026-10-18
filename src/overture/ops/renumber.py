"""Renumber tracks sequentially within each album (and disc)."""

from collections import defaultdict

from overture.ops import OpError, OpResult, OpTrack, patch

ORDERS = ("path", "title", "current")


def renumber(
    tracks: list[OpTrack], *, order: str = "path", start: int = 1, set_total: bool = True
) -> OpResult:
    """Number the tracks of every (album, disc) 1..n in the chosen order.

    order: "path" (file names, natural order), "title", or "current" (existing numbers first,
    unnumbered tracks after, ties by path). With set_total the track total is set to n.
    """
    if order not in ORDERS:
        raise OpError(f"order must be one of: {', '.join(ORDERS)}")
    if start < 0:
        raise OpError("start must not be negative")

    def natural(text: str) -> list[object]:
        import re

        return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]

    def key(t: OpTrack) -> tuple[object, ...]:
        if order == "title":
            return (natural(t.tags.get("title") or ""), natural(t.path))
        if order == "current":
            n = t.tags.get("track_number")
            return (n is None, n or 0, natural(t.path))
        return (natural(t.path),)

    groups: dict[tuple[str, int], list[OpTrack]] = defaultdict(list)
    for t in tracks:
        groups[(t.album_key, t.tags.get("disc_number") or 0)].append(t)

    result = OpResult()
    for group in groups.values():
        ordered = sorted(group, key=key)
        for i, t in enumerate(ordered, start):
            values: dict[str, object] = {"track_number": i}
            if set_total:
                values["track_total"] = start + len(ordered) - 1
            result.patches.append(patch(t, values))
    return result
