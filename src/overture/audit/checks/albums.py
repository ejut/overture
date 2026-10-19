"""Tracks of one album that disagree with each other, and track-number problems."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from overture.audit.checks import Check, Finding, Row, majority
from overture.domain.normalize import normalize_key


@dataclass
class _T:
    id: int
    tags: dict[str, Any]


def _comparable(tags: dict[str, Any], field: str) -> Any:
    """A hashable form of a tag value; empty means no value (None)."""
    value = tags.get(field)
    if isinstance(value, list):
        value = tuple(value)
    return value or None


def _show(value: Any) -> str:
    if value is None:
        return "none"
    return repr(value if isinstance(value, str) else "; ".join(value))


class AlbumConsistency(Check):
    """Tracks sharing an album identity should agree on date, album title and album artist."""

    name = "album_consistency"
    title = "Inconsistent albums"
    description = (
        "Tracks of one album with different dates, titles or album artists. "
        "Fix: use the most common value."
    )
    fixable = True

    _FIELDS = {"date": "date", "album": "title", "album_artists": "album artist"}

    def __init__(self) -> None:
        self._albums: dict[str, list[_T]] = defaultdict(list)

    def observe(self, row: Row) -> Iterable[Finding]:
        self._albums[row.album_key].append(_T(row.id, row.tags))
        return ()

    def finish(self) -> Iterable[Finding]:
        for album_key, tracks in self._albums.items():
            if len(tracks) < 2:
                continue
            for fld, label in self._FIELDS.items():
                values = [_comparable(t.tags, fld) for t in tracks]
                present = [v for v in values if v is not None]
                if len(set(values)) < 2 or not present:
                    continue
                best, clear = majority(present)
                outliers = [t for t, v in zip(tracks, values, strict=True) if v != best]
                counts: dict[Any, int] = defaultdict(int)
                for v in values:
                    counts[v] += 1
                detail = ", ".join(
                    f"{_show(v)} ({c})" for v, c in sorted(counts.items(), key=lambda kv: -kv[1])
                )
                value = list(best) if isinstance(best, tuple) else best
                album = tracks[0].tags.get("album") or album_key
                yield Finding(
                    self.name,
                    "warning",
                    f"Album {album!r}: {label} varies: {detail}",
                    f"album_consistency:{album_key}:{fld}",
                    [t.id for t in (outliers if clear else tracks)],
                    [{"track_id": t.id, "set": {fld: value}, "clear": []} for t in outliers]
                    if clear
                    else None,
                )


class TrackNumbers(Check):
    """Duplicate, missing or out-of-range track numbers within an album disc."""

    name = "track_numbers"
    title = "Track numbering"
    description = "Duplicate numbers, gaps, numbers beyond the track total, disagreeing totals."

    def __init__(self) -> None:
        self._discs: dict[tuple[str, int], list[_T]] = defaultdict(list)

    def observe(self, row: Row) -> Iterable[Finding]:
        if row.tags.get("track_number"):
            self._discs[(row.album_key, row.tags.get("disc_number") or 1)].append(
                _T(row.id, row.tags)
            )
        return ()

    def finish(self) -> Iterable[Finding]:
        for (album_key, disc), tracks in self._discs.items():
            name = tracks[0].tags.get("album") or album_key
            where = f"{name!r}" + (f" disc {disc}" if disc != 1 else "")
            by_number: dict[int, list[int]] = defaultdict(list)
            for t in tracks:
                by_number[t.tags["track_number"]].append(t.id)
            for number, ids in sorted(by_number.items()):
                if len(ids) > 1:
                    yield Finding(
                        self.name,
                        "error",
                        f"{where}: track {number} appears {len(ids)} times",
                        f"track_numbers:dup:{album_key}:{disc}:{number}",
                        ids,
                    )
            if len(tracks) >= 2:
                missing = [n for n in range(1, max(by_number) + 1) if n not in by_number]
                if missing:
                    shown = ", ".join(map(str, missing[:10])) + ("…" if len(missing) > 10 else "")
                    yield Finding(
                        self.name,
                        "info",
                        f"{where}: missing track(s) {shown}",
                        f"track_numbers:gap:{album_key}:{disc}",
                        [t.id for t in tracks],
                    )
            totals = {int(t.tags["track_total"]) for t in tracks if t.tags.get("track_total")}
            if len(totals) > 1:
                yield Finding(
                    self.name,
                    "warning",
                    f"{where}: disagreeing track totals {sorted(totals)}",
                    f"track_numbers:totals:{album_key}:{disc}",
                    [t.id for t in tracks],
                )
            for t in tracks:
                total = t.tags.get("track_total")
                if total and t.tags["track_number"] > total:
                    yield Finding(
                        self.name,
                        "warning",
                        f"{where}: track {t.tags['track_number']} exceeds total {total}",
                        f"track_numbers:over:{t.id}",
                        [t.id],
                    )


class CompilationFlag(Check):
    """Albums made of many different artists that are not marked as compilations."""

    name = "compilation_flag"
    title = "Unmarked compilations"
    description = (
        "Albums whose tracks are by many different artists but carry no compilation flag or "
        "'Various Artists' album artist. Fix: set both."
    )
    fixable = True

    MIN_TRACKS = 4

    def __init__(self) -> None:
        self._albums: dict[str, list[_T]] = defaultdict(list)

    def observe(self, row: Row) -> Iterable[Finding]:
        # Not row.album_key: that includes the artist, which is exactly what differs here.
        album = normalize_key(row.tags.get("album") or "")
        if album:
            self._albums[f"{row.folder}|{album}"].append(_T(row.id, row.tags))
        return ()

    def finish(self) -> Iterable[Finding]:
        for album_key, tracks in self._albums.items():
            if len(tracks) < self.MIN_TRACKS:
                continue
            if any(t.tags.get("compilation") for t in tracks):
                continue
            artists = {normalize_key(t.tags["artists"][0]) for t in tracks if t.tags.get("artists")}
            album_artists = {
                normalize_key(a) for t in tracks for a in (t.tags.get("album_artists") or [])
            }
            if "various artists" in album_artists or len(album_artists) == 1:
                continue  # already handled, or a single explicit album artist
            if len(artists) < max(3, 0.6 * len(tracks)):
                continue
            name = tracks[0].tags.get("album") or album_key
            yield Finding(
                self.name,
                "info",
                f"Album {name!r} has {len(artists)} different artists across {len(tracks)} tracks "
                "but is not marked as a compilation",
                f"compilation_flag:{album_key}",
                [t.id for t in tracks],
                [
                    {
                        "track_id": t.id,
                        "set": {"compilation": True, "album_artists": ["Various Artists"]},
                        "clear": [],
                    }
                    for t in tracks
                ],
            )
