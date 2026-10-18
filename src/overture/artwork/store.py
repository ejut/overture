"""Content-addressed store for cover images (`<data_dir>/artwork/ab/abcdef...`).

Why a store at all, when covers live inside the audio files? Changesets are JSON, so a
cover edit refers to an image by its SHA-1; the bytes wait here until the edit is applied.
Applying also saves the image being replaced, which is what makes cover edits undoable.
Because names are content hashes, entries never change and can be cached forever.
"""

import hashlib
import io
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from overture.config import get_settings

MAX_BYTES = 16 * 1024 * 1024
MAX_PIXELS_SIDE = 10_000
_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png"}


class ArtworkError(ValueError):
    """The data is not an acceptable image."""


@dataclass(frozen=True)
class ImageInfo:
    sha: str
    mime: str
    width: int
    height: int
    size: int


def sha1(data: bytes) -> str:
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def inspect(data: bytes) -> ImageInfo:
    """Validate `data` as a JPEG or PNG and describe it."""
    if not data:
        raise ArtworkError("empty image")
    if len(data) > MAX_BYTES:
        raise ArtworkError(f"image is larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt, (width, height) = img.format or "", img.size
            img.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ArtworkError("not a readable image") from exc
    if fmt not in _FORMATS:
        raise ArtworkError("only JPEG and PNG covers are supported")
    if max(width, height) > MAX_PIXELS_SIDE:
        raise ArtworkError(f"image is larger than {MAX_PIXELS_SIDE}px on a side")
    return ImageInfo(sha1(data), _FORMATS[fmt], width, height, len(data))


def normalize(data: bytes, *, max_px: int | None = None, jpeg: bool = False) -> bytes:
    """Optionally shrink an image to fit `max_px` on its longest side and/or re-encode it as a
    JPEG (transparent areas become white). Returns the input untouched when nothing is asked
    for, or when it is already small enough and in the requested format."""
    info = inspect(data)  # validates before any decoding work
    needs_resize = bool(max_px) and max(info.width, info.height) > (max_px or 0)
    needs_convert = jpeg and info.mime != "image/jpeg"
    if not (needs_resize or needs_convert):
        return data
    with Image.open(io.BytesIO(data)) as source:
        img = source.copy()
    if max_px and needs_resize:
        img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    if jpeg or info.mime == "image/jpeg":
        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            img = background
        img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    else:
        img.save(out, "PNG", optimize=True)
    return out.getvalue()


def sniff_mime(data: bytes) -> str:
    """MIME type from magic bytes, for images that came out of files (not validated)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return "image/jpeg"


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, sha: str) -> Path:
        return self.root / sha[:2] / sha

    def exists(self, sha: str) -> bool:
        return len(sha) == 40 and self._path(sha).is_file()

    def get(self, sha: str) -> bytes | None:
        if len(sha) != 40 or not all(c in "0123456789abcdef" for c in sha):
            return None
        try:
            return self._path(sha).read_bytes()
        except FileNotFoundError:
            return None

    def put(self, data: bytes) -> str:
        """Store `data` (no validation: used for images read from files) and return its SHA-1."""
        sha = sha1(data)
        path = self._path(sha)
        if path.is_file():
            return sha
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return sha

    def put_validated(self, data: bytes) -> ImageInfo:
        info = inspect(data)
        self.put(data)
        return info


def get_store() -> BlobStore:
    return BlobStore(get_settings().data_dir / "artwork")
