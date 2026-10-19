"""Targeted index updates for specific changed paths (what the watcher reports).

Unlike a full scan this touches only the named files and folders: it stats them, re-reads
tags that changed, and removes rows for paths that are gone. Because it deletes on the
strength of single events, it is deliberately conservative: anything that looks like a
mass change (a whole root, or hundreds of rows at once) is handed back to the full scan,
which has the mount-missing safeguards.
"""

import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Engine

from overture.db.repositories import tracks as repo
from overture.library import moves
from overture.library.fileinfo import FileInfo, file_info
from overture.library.scanner import (
    ProgressFn,
    ScanError,
    ScanResult,
    _under,
    ingest,
    walk_audio,
)
from overture.tagio.registry import SUPPORTED_EXTENSIONS

REMOVE_LIMIT = 500


@dataclass
class ReconcileResult:
    scan: ScanResult = field(default_factory=ScanResult)
    needs_full_scan: bool = False


def _hidden(path: str, root: str) -> bool:
    return any(part.startswith(".") for part in Path(os.path.relpath(path, root)).parts)


def reconcile(
    engine: Engine,
    roots: Sequence[Path],
    paths: Sequence[str],
    *,
    workers: int = 1,
    on_progress: ProgressFn | None = None,
) -> ReconcileResult:
    out = ReconcileResult()
    result = out.scan
    root_strs = []
    for configured in roots:
        if not configured.is_dir():
            raise ScanError(f"library root is not a directory: {configured}")
        root_strs.append(str(configured.resolve()))

    found: dict[str, FileInfo] = {}
    walk_errors: list[tuple[str, str]] = []
    folders: list[str] = []  # existing folders: rows under them missing from `found` are gone
    gone: list[str] = []  # paths that no longer exist: rows at or under them are gone
    for path in sorted(set(paths)):
        root = next((r for r in root_strs if _under(path, r)), None)
        if root is None or _hidden(path, root):
            continue
        if path == root:
            out.needs_full_scan = True
        elif os.path.isdir(path):
            folders.append(path)
            found.update(walk_audio(Path(path), walk_errors))
        elif os.path.lexists(path):
            if os.path.splitext(path)[1].lower() in SUPPORTED_EXTENSIONS:
                try:
                    found[path] = file_info(os.stat(path))
                except OSError as exc:
                    result.errors.append((path, str(exc)))
        else:
            gone.append(path)
    result.errors.extend(walk_errors)

    with engine.connect() as conn:
        indexed = repo.load_index_for(conn, list(found), folders + gone)

    protected = [p for p, _ in walk_errors]
    vanished = {
        path: row
        for path, row in indexed.items()
        if path not in found
        and any(_under(path, g) for g in folders + gone)
        and not any(_under(path, p) for p in protected)
    }
    appeared = {p: info for p, info in found.items() if p not in indexed}
    result.moved = len(moves.relocate(engine, indexed, vanished, appeared))

    if len(vanished) > REMOVE_LIMIT:
        out.needs_full_scan = True
        vanished = {}

    ingest(engine, found, indexed, result, workers=workers, on_progress=on_progress)
    with engine.begin() as conn:
        repo.delete_ids(conn, [row.id for row in vanished.values()])
    result.removed = len(vanished)
    return out
