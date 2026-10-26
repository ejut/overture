"""Maps file extensions to tag handlers."""

import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import mutagen
from mutagen import MutagenError
from mutagen.apev2 import APEv2
from mutagen.id3 import ID3

from overture.domain.models import TagPatch, TrackTags
from overture.domain.schema import PatchError
from overture.tagio.apev2 import APEv2Handler
from overture.tagio.asf import ASFHandler
from overture.tagio.base import BaseHandler, TagError, UnsupportedFormatError
from overture.tagio.id3 import (
    AiffHandler,
    DsdiffHandler,
    DsfHandler,
    ID3Handler,
    TrueAudioHandler,
    WaveHandler,
)
from overture.tagio.mp4 import MP4Handler
from overture.tagio.vorbis import OggVorbisHandler, OpusHandler, VorbisHandler

_HANDLERS: tuple[BaseHandler, ...] = (
    VorbisHandler(),
    OggVorbisHandler(),
    OpusHandler(),
    ID3Handler(),
    WaveHandler(),
    AiffHandler(),
    TrueAudioHandler(),
    DsfHandler(),
    DsdiffHandler(),
    MP4Handler(),
    APEv2Handler(),
    ASFHandler(),
)
_BY_EXTENSION: dict[str, BaseHandler] = {ext: h for h in _HANDLERS for ext in h.extensions}

SUPPORTED_EXTENSIONS = frozenset(_BY_EXTENSION)


def get_handler(path: Path) -> BaseHandler:
    try:
        return _BY_EXTENSION[Path(path).suffix.lower()]
    except KeyError:
        raise UnsupportedFormatError(f"unsupported audio format: {path}") from None


@contextmanager
def _as_tag_errors(path: Path) -> Iterator[None]:
    """Whatever a format library raises for a damaged file becomes a TagError, so callers only
    have to handle one kind of failure (a corrupt file must never abort a batch)."""
    try:
        yield
    except (TagError, OSError, PatchError):  # PatchError: the caller's input, not a bad file
        raise
    except (MutagenError, struct.error, ValueError, KeyError, IndexError, UnicodeError) as exc:
        raise TagError(f"{path.name}: {type(exc).__name__}: {exc}") from exc


def read_tags(path: Path) -> TrackTags:
    with _as_tag_errors(path):
        return get_handler(path).read(path)


def audio_length(path: Path) -> float | None:
    """Duration in seconds as the audio stream reports it, or None."""
    try:
        info = mutagen.File(path).info
        length = float(info.length)
    except Exception:
        return None
    return length if length > 0 else None


_LOSSLESS = {
    "FLAC",
    "WAVE",
    "AIFF",
    "WavPack",
    "TrueAudio",
    "DSF",
    "DSDIFF",
    "MonkeysAudio",
    "OptimFROG",
}
_TAG_NAMES = {
    "VCommentDict": "Vorbis comments",
    "OggVCommentDict": "Vorbis comments",
    "OggOpusVComment": "Vorbis comments",
    "MP4Tags": "MP4 atoms",
    "APEv2": "APEv2",
    "ASFTags": "ASF",
    "ID3": "ID3",
}


def audio_info(path: Path) -> dict[str, object]:
    """What the file itself says about the audio and its tags (read on demand, not indexed):
    codec, bitrate, sample rate, channels, bit depth, tag formats. Missing facts are None."""
    with _as_tag_errors(path):
        audio = mutagen.File(path)
        if audio is None:
            raise UnsupportedFormatError(f"unsupported audio format: {path}")
        info = audio.info
        kind = type(audio).__name__
        mp4_codec = getattr(info, "codec", None) if kind == "MP4" else None
        tag_formats: list[str] = []
        handler = get_handler(path)
        if handler.has_id3:
            try:
                id3 = ID3(path) if kind in ("MP3", "MP2") else audio.tags
                if id3 is not None and len(id3):
                    tag_formats.append(f"ID3v2.{id3.version[1]}")
            except MutagenError:
                pass
            if kind == "MP3" and path.stat().st_size >= 128:
                with path.open("rb") as f:
                    f.seek(-128, 2)
                    if f.read(3) == b"TAG":
                        tag_formats.append("ID3v1")
        elif audio.tags is not None:
            tag_formats.append(_TAG_NAMES.get(type(audio.tags).__name__, type(audio.tags).__name__))
        if kind in ("MP3", "MP2"):
            try:
                APEv2(path)
                tag_formats.append("APEv2")
            except MutagenError:
                pass
        bitrate = getattr(info, "bitrate", None)
        lossless = kind in _LOSSLESS or mp4_codec == "alac"
        mode = getattr(info, "bitrate_mode", None)
        channels = getattr(info, "channels", None)
        return {
            "kind": kind,
            "codec": mp4_codec or getattr(info, "codec_description", None) or None,
            "lossless": lossless,
            "bitrate": int(bitrate) if bitrate else None,
            "bitrate_mode": name
            if (name := str(mode).rsplit(".", 1)[-1]) in ("CBR", "VBR", "ABR")
            else None,
            "sample_rate": getattr(info, "sample_rate", None) or None,
            "channels": channels
            if isinstance(channels, int) and not isinstance(channels, bool)
            else None,
            "bits_per_sample": getattr(info, "bits_per_sample", None) or None,
            "encoder": getattr(info, "encoder_info", None) or None,
            "tag_formats": tag_formats,
            "size": path.stat().st_size,
            "modified_ns": path.stat().st_mtime_ns,
        }


def read_cover(path: Path) -> tuple[bytes, str] | None:
    """The file's front cover as (bytes, MIME type), if it has one."""
    with _as_tag_errors(path):
        return get_handler(path).read_cover(path)


def write_tags(path: Path, patch: TagPatch) -> None:
    with _as_tag_errors(path):
        get_handler(path).write(path, patch)
