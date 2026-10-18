"""Thumbnail generation with an on-disk cache keyed by image hash and size."""

import io
import os
import tempfile
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from overture.artwork.store import ArtworkError
from overture.config import get_settings

SIZES = (64, 128, 256, 512)


def _cache_path(sha: str, size: int) -> Path:
    return get_settings().data_dir / "thumbs" / sha[:2] / f"{sha}-{size}.jpg"


def thumbnail(sha: str, data: bytes, size: int) -> bytes:
    """A JPEG fitting in `size` x `size`; generated once per (image, size)."""
    if size not in SIZES:
        raise ValueError(f"size must be one of {SIZES}")
    path = _cache_path(sha, size)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    try:
        with Image.open(io.BytesIO(data)) as source:
            img = source.convert("RGB")
        img.thumbnail((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=82, optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ArtworkError("cannot make a thumbnail of this image") from exc
    result = out.getvalue()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "wb") as fh:
        fh.write(result)
    os.replace(tmp, path)
    return result
