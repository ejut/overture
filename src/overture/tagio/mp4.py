"""MP4/M4A handler (iTunes-style atoms)."""

from pathlib import Path
from typing import Any, ClassVar

from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

from overture.artwork.store import sha1
from overture.domain.models import TrackTags
from overture.tagio.base import BaseHandler, TagWriteError

# Same freeform names Picard writes.
_NS = "----:com.apple.iTunes:"
_RECORDING_KEY = _NS + "MusicBrainz Track Id"
_ALBUM_KEY = _NS + "MusicBrainz Album Id"

_TEXT: dict[str, str] = {
    "title": "\xa9nam",
    "artists": "\xa9ART",
    "album": "\xa9alb",
    "album_artists": "aART",
    "genres": "\xa9gen",
    "composers": "\xa9wrt",
    "comment": "\xa9cmt",
    "date": "\xa9day",
}
_LISTS = {"artists", "album_artists", "genres", "composers"}


def _strings(values: Any) -> list[str]:
    out = []
    for v in values or []:
        text = v.decode("utf-8", "ignore") if isinstance(v, bytes | MP4FreeForm) else str(v)
        if text.strip():
            out.append(text.strip())
    return out


def _pair(values: Any) -> tuple[int | None, int | None]:
    if not values:
        return None, None
    number, total = values[0]
    return number or None, total or None


def _mime(cover: MP4Cover) -> str:
    return "image/png" if cover.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"


class MP4Handler(BaseHandler):
    extensions: ClassVar[tuple[str, ...]] = (".m4a", ".m4b", ".m4p")

    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        tags: Any = MP4(path).tags or {}
        covers = tags.get("covr", [])
        return (bytes(covers[0]), _mime(covers[0])) if covers else None

    def read(self, path: Path) -> TrackTags:
        tags: Any = MP4(path).tags or {}
        data: dict[str, Any] = {}
        for field, key in _TEXT.items():
            values = _strings(tags.get(key))
            data[field] = values if field in _LISTS else (values[0] if values else None)
        data["compilation"] = True if tags.get("cpil") else None
        data["track_number"], data["track_total"] = _pair(tags.get("trkn"))
        data["disc_number"], data["disc_total"] = _pair(tags.get("disk"))
        data["musicbrainz_recordingid"] = next(iter(_strings(tags.get(_RECORDING_KEY))), None)
        data["musicbrainz_albumid"] = next(iter(_strings(tags.get(_ALBUM_KEY))), None)
        covers = tags.get("covr", [])
        data["cover"] = sha1(bytes(covers[0])) if covers else None
        return TrackTags(**data)

    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        tags: Any = audio.tags

        for field, value in changes.items():
            if field in BaseHandler.NUMBER_FIELDS:
                continue
            if field == "cover":
                rest = list(tags.get("covr", []))[1:]  # the first picture is "the cover"
                if value is not None:
                    data, mime = self._cover_bytes(value)
                    fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
                    rest.insert(0, MP4Cover(data, imageformat=fmt))
                _set(tags, "covr", rest)
            elif field == "compilation":
                if value:
                    tags["cpil"] = True
                elif "cpil" in tags:
                    del tags["cpil"]
            elif field in _TEXT:
                _set(
                    tags,
                    _TEXT[field],
                    value if isinstance(value, list) else [value] if value else [],
                )
            elif field == "musicbrainz_recordingid":
                _set(tags, _RECORDING_KEY, [MP4FreeForm(value.encode("ascii"))] if value else [])
            elif field == "musicbrainz_albumid":
                _set(tags, _ALBUM_KEY, [MP4FreeForm(value.encode("ascii"))] if value else [])

        if any(f in changes for f in BaseHandler.NUMBER_FIELDS):
            numbers = self._merged_numbers(path, changes)
            for number, total, key in (
                ("track_number", "track_total", "trkn"),
                ("disc_number", "disc_total", "disk"),
            ):
                if numbers[number] is None and numbers[total] is not None:
                    raise TagWriteError(f"MP4 cannot store {total} without {number}")
                _set(tags, key, [(numbers[number], numbers[total] or 0)] if numbers[number] else [])

        audio.save()


def _set(tags: Any, key: str, values: list[Any]) -> None:
    if values:
        tags[key] = values
    elif key in tags:
        del tags[key]
