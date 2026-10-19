"""Windows Media (ASF) handler: .wma."""

import struct
from pathlib import Path
from typing import Any, ClassVar

from mutagen.asf import ASF
from mutagen.asf._attrs import ASFBoolAttribute, ASFByteArrayAttribute

from overture.artwork.store import sha1, sniff_mime
from overture.domain.models import TrackTags
from overture.tagio._util import parse_int, parse_pair
from overture.tagio.base import BaseHandler, TagWriteError

_TEXT: dict[str, str] = {
    "title": "Title",
    "artists": "Author",
    "album": "WM/AlbumTitle",
    "album_artists": "WM/AlbumArtist",
    "genres": "WM/Genre",
    "composers": "WM/Composer",
    "comment": "Description",
    "date": "WM/Year",
    "musicbrainz_recordingid": "MusicBrainz/Track Id",
    "musicbrainz_albumid": "MusicBrainz/Album Id",
}
_LISTS = {"artists", "album_artists", "genres", "composers"}
_PICTURE = "WM/Picture"
_FRONT_COVER = 3


def _texts(tags: Any, key: str) -> list[str]:
    return [t for t in (str(v.value).strip() for v in tags.get(key, [])) if t]


def _decode_picture(raw: bytes) -> tuple[int, str, bytes] | None:
    """WM/Picture: type (1), size (4), mime (UTF-16, NUL-terminated), description (same), data."""
    try:
        kind, size = struct.unpack_from("<bI", raw)
        rest = raw[5:]
        parts: list[bytes] = []
        for _ in range(2):  # mime, then description
            end = next(i for i in range(0, len(rest) - 1, 2) if rest[i : i + 2] == b"\x00\x00")
            parts.append(rest[:end])
            rest = rest[end + 2 :]
        return kind, parts[0].decode("utf-16-le"), rest[:size]
    except (struct.error, StopIteration, UnicodeDecodeError):
        return None


def _encode_picture(data: bytes, mime: str) -> bytes:
    return (
        struct.pack("<bI", _FRONT_COVER, len(data))
        + mime.encode("utf-16-le")
        + b"\x00\x00"
        + b"\x00\x00"  # empty description
        + data
    )


def _pictures(tags: Any) -> list[tuple[Any, int, str, bytes]]:
    out = []
    for attr in tags.get(_PICTURE, []):
        decoded = _decode_picture(bytes(attr.value))
        if decoded:
            out.append((attr, *decoded))
    return out


class ASFHandler(BaseHandler):
    extensions: ClassVar[tuple[str, ...]] = (".wma",)

    @staticmethod
    def _front(pictures: list[tuple[Any, int, str, bytes]]) -> tuple[Any, int, str, bytes] | None:
        return next(
            (p for p in pictures if p[1] == _FRONT_COVER), pictures[0] if pictures else None
        )

    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        front = self._front(_pictures(ASF(path).tags))
        return (front[3], sniff_mime(front[3])) if front else None

    def read(self, path: Path) -> TrackTags:
        tags: Any = ASF(path).tags
        data: dict[str, Any] = {}
        for field, key in _TEXT.items():
            values = _texts(tags, key)
            data[field] = values if field in _LISTS else (values[0] if values else None)
        flag = tags.get("WM/IsCompilation", [])
        data["compilation"] = True if flag and flag[0].value else None
        track, track_of = parse_pair(next(iter(_texts(tags, "WM/TrackNumber")), None))
        data["track_number"] = track
        data["track_total"] = parse_int(next(iter(_texts(tags, "TotalTracks")), None)) or track_of
        data["disc_number"], data["disc_total"] = parse_pair(
            next(iter(_texts(tags, "WM/PartOfSet")), None)
        )
        front = self._front(_pictures(tags))
        data["cover"] = sha1(front[3]) if front else None
        return TrackTags(**data)

    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        audio = ASF(path)
        tags: Any = audio.tags

        def drop(key: str) -> None:
            if key in tags:
                del tags[key]

        for field, value in changes.items():
            if field in BaseHandler.NUMBER_FIELDS:
                continue
            if field == "cover":
                existing = _pictures(tags)
                front = self._front(existing)
                keep = [a for a, *_ in existing if front is None or a is not front[0]]
                drop(_PICTURE)
                if value is not None:
                    data, mime = self._cover_bytes(value)
                    keep.insert(0, ASFByteArrayAttribute(_encode_picture(data, mime)))
                if keep:
                    tags[_PICTURE] = keep
            elif field == "compilation":
                drop("WM/IsCompilation")
                if value:
                    tags["WM/IsCompilation"] = [ASFBoolAttribute(True)]
            else:
                key = _TEXT[field]
                drop(key)
                if value is not None:
                    tags[key] = value if isinstance(value, list) else [str(value)]

        if any(f in changes for f in BaseHandler.NUMBER_FIELDS):
            numbers = self._merged_numbers(path, changes)
            if numbers["track_number"] is None and numbers["track_total"] is not None:
                raise TagWriteError("WMA cannot store track_total without track_number")
            if numbers["disc_number"] is None and numbers["disc_total"] is not None:
                raise TagWriteError("WMA cannot store disc_total without disc_number")
            drop("WM/TrackNumber")
            drop("TotalTracks")
            drop("WM/PartOfSet")
            if numbers["track_number"] is not None:
                tags["WM/TrackNumber"] = [str(numbers["track_number"])]
            if numbers["track_total"] is not None:
                tags["TotalTracks"] = [str(numbers["track_total"])]
            if numbers["disc_number"] is not None:
                label = str(numbers["disc_number"])
                if numbers["disc_total"] is not None:
                    label += f"/{numbers['disc_total']}"
                tags["WM/PartOfSet"] = [label]
        audio.save()
