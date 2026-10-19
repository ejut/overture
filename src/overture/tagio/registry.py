"""Maps file extensions to tag handlers."""

import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import mutagen
from mutagen import MutagenError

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


def read_cover(path: Path) -> tuple[bytes, str] | None:
    """The file's front cover as (bytes, MIME type), if it has one."""
    with _as_tag_errors(path):
        return get_handler(path).read_cover(path)


def write_tags(path: Path, patch: TagPatch) -> None:
    with _as_tag_errors(path):
        get_handler(path).write(path, patch)
