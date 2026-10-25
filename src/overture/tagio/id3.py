"""ID3v2 handler (MP3)."""

from pathlib import Path
from typing import Any, ClassVar

from mutagen.aiff import AIFF
from mutagen.dsdiff import DSDIFF
from mutagen.dsf import DSF
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCMP,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
    UFID,
    ID3NoHeaderError,
)
from mutagen.trueaudio import TrueAudio
from mutagen.wave import WAVE

from overture import config
from overture.artwork.store import sha1
from overture.domain.models import TrackTags
from overture.tagio._util import parse_pair
from overture.tagio.base import BaseHandler, TagWriteError

_MB_OWNER = "http://musicbrainz.org"
_MB_ALBUM_DESC = "MusicBrainz Album Id"

_TEXT_FRAMES = {
    "title": TIT2,
    "artists": TPE1,
    "album": TALB,
    "album_artists": TPE2,
    "genres": TCON,
    "composers": TCOM,
    "date": TDRC,
}


def _load(path: Path) -> ID3:
    try:
        return ID3(path)
    except ID3NoHeaderError:
        return ID3()


def _cover_frame(tags: ID3) -> Any:
    """The front cover (type 3), else the first embedded picture."""
    frames = tags.getall("APIC")
    return next((f for f in frames if f.type == 3), frames[0] if frames else None)


def _texts(frame: Any) -> list[str]:
    return [t for t in (str(x).strip() for x in frame.text) if t]


class ID3Handler(BaseHandler):
    """Writes the ID3 version chosen in the settings: by default (keep) ID3v2.4 for new tags and
    whatever version a file already has for existing ones.

    v2.3 has no multi-value separator, so multiple artists/genres are joined with "/"
    on save and read back as one string; that is a limitation of the format.
    """

    extensions: ClassVar[tuple[str, ...]] = (".mp3", ".mp2")
    has_id3 = True

    # -- container hooks: MP3 keeps ID3 at the start of the file; WAV and AIFF wrap it in a chunk
    def _tags(self, path: Path) -> ID3:
        return _load(path)

    def _save(self, path: Path, tags: ID3, version: int) -> None:
        tags.save(path, v2_version=version)

    def read_cover(self, path: Path) -> tuple[bytes, str] | None:
        frame = _cover_frame(self._tags(path))
        return (frame.data, frame.mime) if frame else None

    def read(self, path: Path) -> TrackTags:
        tags = self._tags(path)
        cover = _cover_frame(tags)
        data: dict[str, Any] = {"cover": sha1(cover.data) if cover else None}

        for field, frame_cls in _TEXT_FRAMES.items():
            frame = tags.get(frame_cls.__name__)
            if frame is None:
                continue
            values = _texts(frame)
            if field == "genres":
                values = [g for g in frame.genres if g.strip()]
            if field in ("title", "album", "date"):
                data[field] = values[0] if values else None
            else:
                data[field] = values

        for field, key in (("track", "TRCK"), ("disc", "TPOS")):
            frame = tags.get(key)
            number, total = parse_pair(str(frame.text[0]) if frame and frame.text else None)
            data[f"{field}_number"] = number
            data[f"{field}_total"] = total

        comments = [t for f in tags.getall("COMM") for t in _texts(f)]
        data["comment"] = comments[0] if comments else None
        tcmp = tags.get("TCMP")
        data["compilation"] = True if tcmp is not None and _texts(tcmp)[:1] == ["1"] else None

        ufid = tags.get(f"UFID:{_MB_OWNER}")
        if ufid is not None:
            data["musicbrainz_recordingid"] = ufid.data.decode("ascii", "ignore").strip() or None
        album_id = tags.get(f"TXXX:{_MB_ALBUM_DESC}")
        if album_id is not None:
            data["musicbrainz_albumid"] = next(iter(_texts(album_id)), None)

        if len(tags) and tags.version[1] in (2, 3, 4):
            data["id3_version"] = f"2.{tags.version[1]}"

        return TrackTags(**data)

    def _apply(self, path: Path, changes: dict[str, Any]) -> None:
        tags = self._tags(path)
        # The version comes from a conversion asked for, else the setting; "keep" leaves an existing
        # 2.3 tag at 2.3 and gives new tags 2.4 (UTF-8, real multi-value).
        wanted = changes.get("id3_version") or config.get_settings().id3_version
        version = {"2.3": 3, "2.4": 4}.get(wanted) or (3 if tags.version[1] == 3 else 4)
        encoding = 1 if version == 3 else 3  # v2.3 has no UTF-8; use UTF-16

        for field, value in changes.items():
            if field in BaseHandler.NUMBER_FIELDS or field == "id3_version":
                continue
            if field == "cover":
                current = _cover_frame(tags)
                if current is not None:
                    tags.delall(f"APIC:{current.desc}")
                if value is not None:
                    data, mime = self._cover_bytes(value)
                    tags.add(APIC(encoding=encoding, mime=mime, type=3, desc="", data=data))
            elif field == "comment":
                tags.delall("COMM")
                if value is not None:
                    tags.add(COMM(encoding=encoding, lang="eng", desc="", text=[value]))
            elif field == "compilation":
                tags.delall("TCMP")
                if value:
                    tags.add(TCMP(encoding=encoding, text=["1"]))
            elif field in _TEXT_FRAMES:
                frame_cls = _TEXT_FRAMES[field]
                tags.delall(frame_cls.__name__)
                if value is not None:
                    text = value if isinstance(value, list) else [value]
                    tags.add(frame_cls(encoding=encoding, text=text))
            elif field == "musicbrainz_recordingid":
                tags.delall(f"UFID:{_MB_OWNER}")
                if value is not None:
                    tags.add(UFID(owner=_MB_OWNER, data=value.encode("ascii")))
            elif field == "musicbrainz_albumid":
                tags.delall(f"TXXX:{_MB_ALBUM_DESC}")
                if value is not None:
                    tags.add(TXXX(encoding=encoding, desc=_MB_ALBUM_DESC, text=[value]))

        if any(f in changes for f in BaseHandler.NUMBER_FIELDS):
            numbers = self._merged_numbers(path, changes)
            for number, total, frame_cls in (
                ("track_number", "track_total", TRCK),
                ("disc_number", "disc_total", TPOS),
            ):
                tags.delall(frame_cls.__name__)
                if numbers[number] is None and numbers[total] is not None:
                    raise TagWriteError(f"ID3 cannot store {total} without {number}")
                if numbers[number] is not None:
                    label = str(numbers[number])
                    if numbers[total] is not None:
                        label += f"/{numbers[total]}"
                    tags.add(frame_cls(encoding=encoding, text=[label]))

        # Frames are converted to the version being written (TDRC <-> TYER+TDAT+TIME, the separators
        # of multi-value text): mutagen would otherwise write a 2.4 frame into a 2.3 tag.
        tags.update_to_v23() if version == 3 else tags.update_to_v24()
        self._save(path, tags, version)

    def _matches(self, path: Path, field: str, expected: Any, actual: Any) -> bool:
        if super()._matches(path, field, expected, actual):
            return True
        # v2.3 keeps a date as year plus day and month: a month alone (1995-08) comes back as 1995.
        if (
            field == "date"
            and isinstance(expected, str)
            and isinstance(actual, str)
            and expected.startswith(actual)
            and self._tags(path).version[1] == 3
        ):
            return True
        # v2.3 joins multiple values with "/" on save.
        if (
            isinstance(expected, list)
            and isinstance(actual, list)
            and self._tags(path).version[1] == 3
        ):
            return "/".join(expected) == "/".join(actual)
        return False


class _RiffLikeID3Handler(ID3Handler):
    """ID3 tags inside a WAV or AIFF container (mutagen's WAVE / AIFF wrappers)."""

    container: ClassVar[Any]

    def _tags(self, path: Path) -> ID3:
        audio = self.container(path)
        return audio.tags if audio.tags is not None else ID3()

    def _save(self, path: Path, tags: ID3, version: int) -> None:
        audio = self.container(path)
        if audio.tags is None:
            audio.add_tags()
        audio.tags.clear()
        for frame in tags.values():
            audio.tags.add(frame)
        audio.save(v2_version=version)


class WaveHandler(_RiffLikeID3Handler):
    extensions: ClassVar[tuple[str, ...]] = (".wav",)
    container = WAVE


class AiffHandler(_RiffLikeID3Handler):
    extensions: ClassVar[tuple[str, ...]] = (".aif", ".aiff")
    container = AIFF


class TrueAudioHandler(_RiffLikeID3Handler):
    extensions: ClassVar[tuple[str, ...]] = (".tta",)
    container = TrueAudio


class DsfHandler(_RiffLikeID3Handler):
    extensions: ClassVar[tuple[str, ...]] = (".dsf",)
    container = DSF


class DsdiffHandler(_RiffLikeID3Handler):
    extensions: ClassVar[tuple[str, ...]] = (".dff",)
    container = DSDIFF
