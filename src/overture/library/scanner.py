"""Full and incremental library scans.

A scan walks the library roots, compares (mtime, size) with the index, reads tags only
for new or changed files (in a process pool), and upserts them in batches. Rows for
files that disappeared are deleted, with safeguards against mass-deleting when a
mount is missing or a directory was unreadable.
"""

import os
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from overture.db.repositories import tracks as repo
from overture.db.repositories.tracks import IndexedRow
from overture.domain.models import TrackTags
from overture.domain.normalize import album_key, artist_key, effective_album_artist
from overture.library import moves
from overture.library.fileinfo import FileInfo, file_info
from overture.tagio.registry import SUPPORTED_EXTENSIONS, audio_length, read_tags

ProgressFn = Callable[[int, int], None]


class ScanError(Exception):
    """The scan was refused before changing anything."""


@dataclass
class ScanResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    moved: int = 0
    unchanged: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def _is_utf8(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _printable(path: str) -> str:
    return path.encode("utf-8", "backslashreplace").decode("utf-8")


def walk_audio(root: Path, errors: list[tuple[str, str]]) -> Iterator[tuple[str, FileInfo]]:
    """Yield (path, FileInfo) for supported files under `root`.

    Dot-files and dot-directories are skipped (AppleDouble `._x.mp3`, our own temp files,
    NAS metadata folders). Directory symlinks are followed, loops are guarded by inode.
    Anything unreadable is appended to `errors` instead of raised.
    """
    stack = [str(root)]
    visited: set[tuple[int, int]] = set()
    while stack:
        directory = stack.pop()
        try:
            st = os.stat(directory)
            if (st.st_dev, st.st_ino) in visited:
                continue
            visited.add((st.st_dev, st.st_ino))
            with os.scandir(directory) as it:
                entries = list(it)
        except OSError as exc:
            errors.append((directory, str(exc)))
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if not _is_utf8(entry.path):
                # Linux allows any bytes in a name; SQLite and JSON do not. Report, never crash.
                errors.append((_printable(entry.path), "file name is not valid UTF-8"))
                continue
            try:
                if entry.is_dir():
                    stack.append(entry.path)
                elif os.path.splitext(entry.name)[1].lower() in SUPPORTED_EXTENSIONS:
                    st = entry.stat()
                    if st.st_size == 0:
                        errors.append((entry.path, "empty file"))
                        continue
                    yield entry.path, file_info(st)
            except OSError as exc:
                errors.append((entry.path, str(exc)))


def track_row(path: str, info: FileInfo, tags: TrackTags) -> dict[str, Any]:
    folder = os.path.dirname(path)
    return {
        "path": path,
        "mtime_ns": info.mtime_ns,
        "size": info.size,
        "device": info.device,
        "inode": info.inode,
        "tags": tags.model_dump(),
        "title": tags.title or "",
        "artist": ", ".join(tags.artists),
        "album": tags.album or "",
        "album_artist": effective_album_artist(tags),
        "track_number": tags.track_number,
        "disc_number": tags.disc_number,
        "artist_key": artist_key(tags),
        "album_key": album_key(tags, folder),
        "folder": folder,
        "added_ns": info.added_ns,
    }


def _read_one(path: str) -> tuple[str, dict[str, Any] | None, str | None, float | None]:
    """Process-pool worker: must stay a picklable top-level function."""
    try:
        return path, read_tags(Path(path)).model_dump(), None, audio_length(Path(path))
    except Exception as exc:  # corrupt files must not abort a scan
        return path, None, f"{type(exc).__name__}: {exc}", None


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip(os.sep) + os.sep)


def ingest(
    engine: Engine,
    found: dict[str, FileInfo],
    indexed: dict[str, IndexedRow],
    result: ScanResult,
    *,
    workers: int = 1,
    batch_size: int = 500,
    on_progress: ProgressFn | None = None,
    force: bool = False,
) -> None:
    """Read tags for files in `found` that are new or differ from `indexed` (all of them with
    `force`), and upsert them."""
    todo = []
    identity = []
    for path, info in found.items():
        known = indexed.get(path)
        if force or known is None or (known.mtime_ns, known.size) != (info.mtime_ns, info.size):
            todo.append(path)
        else:
            result.unchanged += 1
            if (known.device, known.inode) != (info.device, info.inode):
                identity.append({"b_id": known.id, "b_device": info.device, "b_inode": info.inode})
    if identity:  # rows from before inodes were recorded, or a remounted device
        with engine.begin() as conn:
            repo.set_identity(conn, identity)

    # Stat was taken before the read below. If a file changes in between, the stored
    # mtime is older than its content and the next scan simply re-reads it.
    def results() -> Iterator[tuple[str, dict[str, Any] | None, str | None, float | None]]:
        if workers > 1 and len(todo) > 1:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                yield from pool.map(_read_one, todo, chunksize=32)
        else:
            yield from map(_read_one, todo)

    batch: list[dict[str, Any]] = []

    def flush() -> None:
        with engine.begin() as conn:
            repo.upsert_many(conn, batch)
        batch.clear()

    for done, (path, tag_data, error, length) in enumerate(results(), 1):
        if error is not None or tag_data is None:
            result.errors.append((path, error or "unreadable"))
        else:
            batch.append(
                {**track_row(path, found[path], TrackTags(**tag_data)), "length_s": length}
            )
            if path in indexed:
                result.updated += 1
            else:
                result.added += 1
            if len(batch) >= batch_size:
                flush()
        if on_progress:
            on_progress(done, len(todo))
    flush()


def scan(
    engine: Engine,
    roots: Sequence[Path],
    *,
    workers: int = 1,
    batch_size: int = 500,
    on_progress: ProgressFn | None = None,
    force: bool = False,
) -> ScanResult:
    """Index the library. With `force`, re-read every file even if it looks unchanged (after
    an upgrade that records new tags, or when something is suspected to be out of sync)."""
    result = ScanResult()
    root_strs = []
    for configured in roots:
        if not configured.is_dir():
            raise ScanError(f"library root is not a directory: {configured}")
        root_strs.append(str(configured.resolve()))

    # Walk everything first so safety checks happen before the index is touched.
    found: dict[str, FileInfo] = {}
    walk_errors: list[tuple[str, str]] = []
    for root in root_strs:
        before = len(found)
        for path, info in walk_audio(Path(root), walk_errors):
            found[path] = info
        count = len(found) - before
        if count == 0:
            result.errors.append((root, "no audio files found"))
    result.errors.extend(walk_errors)

    with engine.connect() as conn:
        indexed = {
            p: v for p, v in repo.load_index(conn).items() if any(_under(p, r) for r in root_strs)
        }

    for root in root_strs:
        had_rows = any(_under(p, root) for p in indexed)
        has_files = any(_under(p, root) for p in found)
        if had_rows and not has_files:
            raise ScanError(
                f"{root} is indexed but now contains no audio files; refusing to delete "
                "everything (is the music volume mounted?)"
            )

    # Never delete rows we couldn't see because a directory/file errored during the walk.
    protected = [p for p, _ in walk_errors]
    vanished = {
        p: row
        for p, row in indexed.items()
        if p not in found and not any(_under(p, q) for q in protected)
    }
    appeared = {p: info for p, info in found.items() if p not in indexed}
    result.moved = len(moves.relocate(engine, indexed, vanished, appeared))

    ingest(
        engine,
        found,
        indexed,
        result,
        workers=workers,
        batch_size=batch_size,
        on_progress=on_progress,
        force=force,
    )

    with engine.begin() as conn:
        repo.delete_ids(conn, [row.id for row in vanished.values()])
    result.removed = len(vanished)
    return result
