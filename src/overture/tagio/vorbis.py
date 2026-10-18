"""Vorbis-comment handler (FLAC; Ogg and Opus would share the field table)."""

from pathlib import Path
from typing import Any, ClassVar

from mutagen.flac import FLAC, Picture

from overture.artwork.store import inspect, sha1
from overture.domain.models import TrackTags
from overture.domain.schema import LIST_FIELDS
from overture.tagio._util import parse_int, parse_pair
from overture.tagio.base import BaseHandler

# field -> (key written, extra keys read as fallbacks and removed on write)
_FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "title": ("TITLE", ()),
    "artists": ("ARTIST", ()),
    "album": ("ALBUM", ()),
    "album_artists": ("ALBUMARTIST", ("ALBUM ARTIST",)),
    "genres": ("GENRE", ()),
    "date": ("DATE", ("YEAR",)),
    "musicbrainz_recordingid": ("MUSICBRAINZ_TRACKID", ()),
    "musicbrainz_albumid": ("MUSICBRAINZ_ALBUMID", ()),
}
_TRACK_TOTAL_KEYS = ("TRACKTOTAL", "TOTALTRACKS")
_DISC_TOTAL_KEYS = ("DISCTOTAL", "TOTALDISCS")


def _values(tags: Any, *keys: str) -> list[str]:
    """Values of the first key that has any non-blank entry (lookups are case-insensitive)."""
    for key in keys:
        found = [v.strip() for v in tags.get(key, []) if v.strip()]
        if found:
            return found
    return []


def _first(tags: Any, *keys: str) -> str | None:
    values = _values(tags, *keys)
    return values[0] if values else None


def _remove(tags: Any, *keys: str) -> None:
    for key in keys:
        if key in tags:
            del tags[key]


class VorbisHandler(BaseHandler):
    extensions: ClassVar[tuple[str, ...]] = (".flac",)

    @staticmethod
    def _cover_picture(audio: FLAC) -> Picture | None:
        """The front cover (type 3), else the first embedded picture."""
        pictures = audio.pictures
        return next((p for p in pictures if p.type == 3), pictures[0] if pictures else None)

    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        pic = self._cover_picture(FLAC(path))
        return (pic.data, pic.mime) if pic else None

    def read(self, path: Path) -> TrackTags:
        audio = FLAC(path)
        pic = self._cover_picture(audio)
        cover = sha1(pic.data) if pic else None
        tags = audio.tags
        if tags is None:
            return TrackTags(cover=cover)

        data: dict[str, Any] = {"cover": cover}
        for field, (key, aliases) in _FIELDS.items():
            values = _values(tags, key, *aliases)
            data[field] = values if field in LIST_FIELDS else (values[0] if values else None)

        track, track_of = parse_pair(_first(tags, "TRACKNUMBER"))
        disc, disc_of = parse_pair(_first(tags, "DISCNUMBER"))
        data["track_number"] = track
        data["disc_number"] = disc
        data["track_total"] = parse_int(_first(tags, *_TRACK_TOTAL_KEYS)) or track_of
        data["disc_total"] = parse_int(_first(tags, *_DISC_TOTAL_KEYS)) or disc_of
        return TrackTags(**data)

    def _set_cover(self, audio: FLAC, sha: str | None) -> None:
        current = self._cover_picture(audio)
        others = [p for p in audio.pictures if p is not current]
        audio.clear_pictures()
        for pic in others:
            audio.add_picture(pic)
        if sha is not None:
            data, mime = self._cover_bytes(sha)
            info = inspect(data)
            pic = Picture()
            pic.type, pic.mime, pic.desc, pic.data = 3, mime, "", data
            pic.width, pic.height, pic.depth, pic.colors = info.width, info.height, 24, 0
            audio.add_picture(pic)

    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        audio = FLAC(path)
        if audio.tags is None:
            audio.add_tags()
        tags: Any = audio.tags

        # Number and total are stored in separate keys; rewrite both if either changes
        # so a legacy "3/12" TRACKNUMBER is normalized instead of left contradicting us.
        if any(f in changes for f in BaseHandler.NUMBER_FIELDS):
            numbers = self._merged_numbers(path, changes)
            for number, total, total_keys, key in (
                ("track_number", "track_total", _TRACK_TOTAL_KEYS, "TRACKNUMBER"),
                ("disc_number", "disc_total", _DISC_TOTAL_KEYS, "DISCNUMBER"),
            ):
                _remove(tags, key, *total_keys)
                if numbers[number] is not None:
                    tags[key] = [str(numbers[number])]
                if numbers[total] is not None:
                    tags[total_keys[0]] = [str(numbers[total])]

        if "cover" in changes:
            self._set_cover(audio, changes["cover"])

        for field, value in changes.items():
            if field in BaseHandler.NUMBER_FIELDS or field == "cover":
                continue
            key, aliases = _FIELDS[field]
            _remove(tags, key, *aliases)
            if value is not None:
                tags[key] = value if isinstance(value, list) else [value]

        audio.save()
