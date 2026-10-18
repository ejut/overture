"""Maps file extensions to tag handlers."""

from pathlib import Path

from overture.domain.models import TagPatch, TrackTags
from overture.tagio.base import BaseHandler, UnsupportedFormatError
from overture.tagio.id3 import ID3Handler
from overture.tagio.mp4 import MP4Handler
from overture.tagio.vorbis import OggVorbisHandler, OpusHandler, VorbisHandler

_HANDLERS: tuple[BaseHandler, ...] = (
    VorbisHandler(),
    OggVorbisHandler(),
    OpusHandler(),
    ID3Handler(),
    MP4Handler(),
)
_BY_EXTENSION: dict[str, BaseHandler] = {ext: h for h in _HANDLERS for ext in h.extensions}

SUPPORTED_EXTENSIONS = frozenset(_BY_EXTENSION)


def get_handler(path: Path) -> BaseHandler:
    try:
        return _BY_EXTENSION[Path(path).suffix.lower()]
    except KeyError:
        raise UnsupportedFormatError(f"unsupported audio format: {path}") from None


def read_tags(path: Path) -> TrackTags:
    return get_handler(path).read(path)


def write_tags(path: Path, patch: TagPatch) -> None:
    get_handler(path).write(path, patch)
