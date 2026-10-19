"""APEv2 tags: WavPack, Monkey's Audio and Musepack.

Only WavPack is covered by the test fixtures (there is no encoder for the others to make a
file with); the three share this code, and a file mutagen cannot open is reported, not fatal.
"""

from pathlib import Path
from typing import Any, ClassVar

from mutagen.apev2 import BINARY, APEValue
from mutagen.monkeysaudio import MonkeysAudio
from mutagen.musepack import Musepack
from mutagen.wavpack import WavPack

from overture.artwork.store import sniff_mime
from overture.domain.models import TrackTags
from overture.tagio._util import parse_pair
from overture.tagio.base import BaseHandler, TagWriteError

# field -> (key written, aliases read and removed on write)
_TEXT: dict[str, tuple[str, tuple[str, ...]]] = {
    "title": ("Title", ()),
    "artists": ("Artist", ()),
    "album": ("Album", ()),
    "album_artists": ("Album Artist", ("AlbumArtist",)),
    "genres": ("Genre", ()),
    "composers": ("Composer", ()),
    "comment": ("Comment", ()),
    "date": ("Year", ("Date",)),
    "musicbrainz_recordingid": ("MUSICBRAINZ_TRACKID", ()),
    "musicbrainz_albumid": ("MUSICBRAINZ_ALBUMID", ()),
}
_LISTS = {"artists", "album_artists", "genres", "composers"}
_COVER_KEY = "Cover Art (Front)"


def _texts(tags: Any, *keys: str) -> list[str]:
    """Values of the first key with any text (APEv2 keys are case-insensitive; multiple
    values are NUL-separated)."""
    for key in keys:
        item = tags.get(key)
        if item is None or item.kind == BINARY:
            continue
        found = [v.strip() for v in str(item.value).split("\x00") if v.strip()]
        if found:
            return found
    return []


def _cover_item(tags: Any) -> Any:
    item = tags.get(_COVER_KEY)
    if item is not None and item.kind == BINARY:
        return item
    for key in tags:
        if key.lower().startswith("cover art") and tags[key].kind == BINARY:
            return tags[key]
    return None


def _cover_bytes(item: Any) -> bytes | None:
    # A binary item is "<file name>\0<image bytes>".
    _, sep, data = bytes(item.value).partition(b"\x00")
    return data if sep and data else None


class APEv2Handler(BaseHandler):
    extensions: ClassVar[tuple[str, ...]] = (".wv", ".ape", ".mpc")

    def _open(self, path: Path) -> Any:
        container = {".wv": WavPack, ".ape": MonkeysAudio, ".mpc": Musepack}[path.suffix.lower()]
        return container(path)

    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        tags = self._open(path).tags
        item = _cover_item(tags) if tags is not None else None
        data = _cover_bytes(item) if item is not None else None
        return (data, sniff_mime(data)) if data else None

    def read(self, path: Path) -> TrackTags:
        tags: Any = self._open(path).tags
        if tags is None:
            return TrackTags()
        data: dict[str, Any] = {}
        for field, (key, aliases) in _TEXT.items():
            values = _texts(tags, key, *aliases)
            data[field] = values if field in _LISTS else (values[0] if values else None)
        data["compilation"] = True if _texts(tags, "Compilation")[:1] == ["1"] else None
        data["track_number"], data["track_total"] = parse_pair(
            next(iter(_texts(tags, "Track")), None)
        )
        data["disc_number"], data["disc_total"] = parse_pair(next(iter(_texts(tags, "Disc")), None))
        item = _cover_item(tags)
        cover = _cover_bytes(item) if item is not None else None
        if cover:
            from overture.artwork.store import sha1

            data["cover"] = sha1(cover)
        return TrackTags(**data)

    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        audio = self._open(path)
        if audio.tags is None:
            audio.add_tags()
        tags: Any = audio.tags

        def drop(*keys: str) -> None:
            for key in keys:
                if key in tags:
                    del tags[key]

        for field, value in changes.items():
            if field in BaseHandler.NUMBER_FIELDS:
                continue
            if field == "cover":
                drop(_COVER_KEY)
                if value is not None:
                    data, _ = self._cover_bytes(value)
                    tags[_COVER_KEY] = APEValue(b"cover\x00" + data, BINARY)
            elif field == "compilation":
                drop("Compilation")
                if value:
                    tags["Compilation"] = "1"
            else:
                key, aliases = _TEXT[field]
                drop(key, *aliases)
                if value is not None:
                    tags[key] = value if isinstance(value, list) else str(value)

        if any(f in changes for f in BaseHandler.NUMBER_FIELDS):
            numbers = self._merged_numbers(path, changes)
            for number, total, key in (
                ("track_number", "track_total", "Track"),
                ("disc_number", "disc_total", "Disc"),
            ):
                drop(key)
                if numbers[number] is None and numbers[total] is not None:
                    raise TagWriteError(f"APEv2 cannot store {total} without {number}")
                if numbers[number] is not None:
                    label = str(numbers[number])
                    if numbers[total] is not None:
                        label += f"/{numbers[total]}"
                    tags[key] = label
        audio.save()
