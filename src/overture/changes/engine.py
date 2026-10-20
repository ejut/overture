"""Stage, preview, apply and undo changesets.

Staging reads only the index (no file I/O), so a changeset of thousands of tracks is
cheap to build and review. Applying re-checks every file against the staged pre-image
before writing, so edits made elsewhere are never silently overwritten. Each item is
committed on its own, which makes an interrupted apply resumable: re-running it skips
what was done and finishes the rest.
"""

import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, select

from overture.artwork.store import get_store
from overture.changes import conflicts
from overture.changes.backup import BackupStore
from overture.changes.diff import changed_fields, norm
from overture.db.repositories import changesets as repo
from overture.db.repositories import tracks as tracks_repo
from overture.db.tables import Track
from overture.domain.models import TagPatch
from overture.domain.schema import PatchError, coerce_patch
from overture.library.fileinfo import file_info
from overture.library.scanner import track_row
from overture.security.paths import PathOutsideRootError, resolve_in_roots
from overture.tagio.base import TagError
from overture.tagio.registry import SUPPORTED_EXTENSIONS, read_tags, write_tags

ProgressFn = Callable[[int, int], None]

_CHUNK = 200
# One writer at a time: applies and undos of different changesets must not interleave
# on the same files.
_WRITE_LOCK = threading.Lock()


class ChangesetError(Exception):
    pass


class NotFoundError(ChangesetError):
    pass


class ReadOnlyError(ChangesetError):
    """Writes are disabled (OVERTURE_READ_ONLY)."""


class StateError(ChangesetError):
    """The operation does not apply to the changeset's current state."""


class StageError(ChangesetError):
    """Nothing was staged; `errors` lists (path, reason) for every rejected patch."""

    def __init__(self, errors: list[tuple[str, str]]) -> None:
        super().__init__(f"{len(errors)} patch(es) rejected")
        self.errors = errors


@dataclass
class RunResult:
    """Outcome of an apply or undo run."""

    done: int = 0  # items written (or found already in the target state)
    conflicts: int = 0
    failed: int = 0
    status: str = ""


@dataclass
class Summary:
    id: int
    label: str
    status: str
    created_at: Any
    updated_at: Any
    counts: dict[str, int] = field(default_factory=dict)


def _lookup(conn: Connection, paths: list[str]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for i in range(0, len(paths), 500):
        rows = conn.execute(
            select(Track.path, Track.tags).where(Track.path.in_(paths[i : i + 500]))
        )
        found.update({p: tags for p, tags in rows})
    return found


def _is_companion(path: str) -> bool:
    """Not an audio file: moved along with its album but never read, indexed or tagged."""
    return os.path.splitext(path)[1].lower() not in SUPPORTED_EXTENSIONS


def _index_key(path: Path) -> str:
    # The scanner stores paths under the resolved root without resolving the file itself.
    return str(path.parent.resolve() / path.name)


def stage(
    engine: Engine,
    patches: Sequence[TagPatch],
    roots: Sequence[Path],
    *,
    label: str = "",
    renames: Mapping[str, str] | None = None,
) -> int:
    """Validate `patches` against the index and store them as a changeset. All or nothing.

    `renames` maps a file's current path to the path it should be moved to. A rename is stored
    as the pseudo-field `path` of the item (new value in `patch`, old in `before`), so it is
    diffed, conflict-checked and undone like any tag.
    """
    if not patches and not renames:
        raise StageError([("", "no patches given")])

    errors: list[tuple[str, str]] = []
    wanted: dict[str, dict[str, Any]] = {}
    for patch in patches:
        try:
            resolve_in_roots(patch.path, list(roots))
            changes = coerce_patch(patch)
        except (PathOutsideRootError, PatchError) as exc:
            errors.append((str(patch.path), str(exc)))
            continue
        cover = changes.get("cover")
        if cover is not None and not get_store().exists(cover):
            errors.append((str(patch.path), "cover: unknown image id; upload it first"))
            continue
        key = _index_key(patch.path)
        if key in wanted:
            errors.append((str(patch.path), "path appears more than once"))
        wanted[key] = changes

    new_paths: dict[str, str] = {}
    for old, new in (renames or {}).items():
        key = _index_key(Path(old))
        try:
            resolve_in_roots(old, list(roots))
            resolve_in_roots(new, list(roots))
        except PathOutsideRootError as exc:
            errors.append((old, str(exc)))
            continue
        if new == key:
            continue
        new_paths[key] = str(new)
        wanted.setdefault(key, {})

    with engine.begin() as conn:
        indexed = _lookup(conn, list(wanted))
        items = []
        for path, changes in wanted.items():
            if path not in indexed and path in new_paths and _is_companion(path):
                # A file that travels with its album (cover.jpg, .cue): not indexed, only moved.
                if not os.path.isfile(path):
                    errors.append((path, "file does not exist"))
                    continue
                items.append(
                    {
                        "path": path,
                        "patch": {"path": new_paths[path]},
                        "before": {"path": path},
                        "status": "pending",
                    }
                )
                continue
            if path not in indexed:
                errors.append((path, "not in the library index (run a scan?)"))
                continue
            current = indexed[path]
            patch_ = changed_fields(current, changes)
            after = {f: norm(v) for f, v in patch_.items()}
            before = {f: norm(current.get(f)) for f in patch_}
            if path in new_paths:
                after["path"], before["path"] = new_paths[path], path
            items.append(
                {
                    "path": path,
                    "patch": after,
                    "before": before,
                    "status": "pending" if after else "unchanged",
                }
            )
        if errors:
            raise StageError(errors)
        return repo.create(conn, label, items)


def _require(conn: Connection, cs_id: int) -> Any:
    row = repo.get(conn, cs_id)
    if row is None:
        raise NotFoundError(f"changeset {cs_id} does not exist")
    return row


def summary(engine: Engine, cs_id: int) -> Summary:
    with engine.connect() as conn:
        row = _require(conn, cs_id)
        return Summary(
            row.id, row.label, row.status, row.created_at, row.updated_at, repo.counts(conn, cs_id)
        )


def status_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return repo.status_counts(conn)


def list_changesets(
    engine: Engine,
    *,
    before_id: int | None = None,
    limit: int = 50,
    statuses: Sequence[str] = (),
) -> list[Summary]:
    with engine.connect() as conn:
        rows = repo.list_page(conn, before_id, limit, statuses)
        counts = repo.counts_for(conn, [r.id for r in rows])
    return [
        Summary(r.id, r.label, r.status, r.created_at, r.updated_at, counts[r.id]) for r in rows
    ]


def preview(
    engine: Engine, cs_id: int, *, after_id: int = 0, limit: int = 100, statuses: Sequence[str] = ()
) -> list[Any]:
    """A page of items (path, status, error, patch, before), ordered by item id."""
    with engine.connect() as conn:
        _require(conn, cs_id)
        return repo.items_page(conn, cs_id, after_id=after_id, limit=limit, statuses=statuses)


def discard(engine: Engine, cs_id: int) -> None:
    """Delete a changeset that never wrote anything."""
    with engine.begin() as conn:
        row = _require(conn, cs_id)
        counts = repo.counts(conn, cs_id)
        if row.status != "staged" or counts.get("applied") or counts.get("undo_conflict"):
            raise StateError("only changesets with nothing applied can be discarded")
        repo.delete_changeset(conn, cs_id)


def _final_status(counts: dict[str, int]) -> str:
    applied = counts.get("applied", 0) + counts.get("undo_conflict", 0)
    undone = counts.get("undone", 0)
    open_ = sum(counts.get(s, 0) for s in ("pending", "conflict", "failed"))
    if applied == 0 and undone == 0:
        return "staged"
    if applied == 0 and open_ == 0:
        return "undone"
    if undone == 0 and counts.get("undo_conflict", 0) == 0 and open_ == 0:
        return "applied"
    return "partial"


def _as_patch(path: str, values: dict[str, Any]) -> TagPatch:
    return TagPatch(
        path=Path(path),
        set={f: v for f, v in values.items() if norm(v) is not None},
        clear=[f for f, v in values.items() if norm(v) is None],
    )


def _refresh_index(conn: Connection, path: str) -> None:
    info = file_info(os.stat(path))
    tags = read_tags(Path(path))
    tracks_repo.upsert_many(conn, [track_row(path, info, tags)])


def _todo(undo: bool) -> tuple[str, ...]:
    return ("applied", "undo_conflict") if undo else ("pending", "conflict", "failed")


def preflight(engine: Engine, cs_id: int, *, undo: bool, read_only: bool) -> int:
    """Check that an apply/undo can run and return how many items it would process.
    Raises the same errors the run itself would, so callers can reject early."""
    if read_only:
        raise ReadOnlyError("Overture is in read-only mode")
    with engine.connect() as conn:
        _require(conn, cs_id)
        total = sum(repo.counts(conn, cs_id).get(s, 0) for s in _todo(undo))
    if total == 0:
        raise StateError("nothing to " + ("undo" if undo else "apply"))
    return total


def _run(
    engine: Engine,
    cs_id: int,
    *,
    undo: bool,
    read_only: bool,
    on_progress: ProgressFn | None,
    backup: BackupStore | None = None,
    roots: Sequence[Path] = (),
) -> RunResult:
    todo = _todo(undo)
    ok_status, conflict_status = ("undone", "undo_conflict") if undo else ("applied", "conflict")

    with _WRITE_LOCK:
        total = preflight(engine, cs_id, undo=undo, read_only=read_only)

        result = RunResult()
        processed = 0
        after_id = 0
        while True:
            with engine.connect() as conn:
                page = repo.items_page(conn, cs_id, after_id=after_id, limit=_CHUNK, statuses=todo)
            if not page:
                break
            for item in page:
                after_id = item.id
                source, target = (item.patch, item.before) if undo else (item.before, item.patch)
                status, error = _process(
                    engine,
                    item.path,
                    source,
                    target,
                    None if undo or backup is None else partial(backup.backup, cs_id),
                    roots,
                )
                if status == "ok":
                    result.done += 1
                    status = ok_status
                elif status == "conflict":
                    result.conflicts += 1
                    status = conflict_status
                else:
                    result.failed += 1
                with engine.begin() as conn:
                    repo.set_item(conn, item.id, status, error)
                processed += 1
                if on_progress:
                    on_progress(processed, total)

        with engine.begin() as conn:
            result.status = _final_status(repo.counts(conn, cs_id))
            repo.set_status(conn, cs_id, result.status)
    return result


def _tidy_empty_dirs(start: Path, roots: Sequence[Path]) -> None:
    """Remove directories emptied by a move, up to (never including) the library root."""
    resolved_roots = {r.resolve() for r in roots}
    directory = start
    while directory.resolve() not in resolved_roots and any(
        directory.resolve().is_relative_to(r) for r in resolved_roots
    ):
        try:
            directory.rmdir()  # fails (and we stop) as soon as something is still inside
        except OSError:
            return
        directory = directory.parent


def _move_file(
    engine: Engine, path: str, dest: str, roots: Sequence[Path], *, indexed: bool = True
) -> tuple[str, str | None]:
    """Rename `path` to `dest` (never overwriting) and carry the index row and other changeset
    items along. Returns (status, error)."""
    try:
        if os.path.exists(path):
            if os.path.lexists(dest) and not os.path.samefile(path, dest):
                return "conflict", f"target already exists: {dest}"
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.rename(path, dest)
            _tidy_empty_dirs(Path(path).parent, roots)
        elif not os.path.exists(dest):
            return "conflict", "file no longer exists"
        # else: an earlier, interrupted run already moved it
        with engine.begin() as conn:
            if indexed:
                tracks_repo.rename_path(conn, path, dest)
            repo.remap_paths(conn, {path: dest})
            if indexed:
                _refresh_index(conn, dest)
    except OSError as exc:
        return "failed", str(exc)
    return "ok", None


def _process(
    engine: Engine,
    path: str,
    source: dict[str, Any],
    target: dict[str, Any],
    backup: Callable[[Path], object] | None = None,
    roots: Sequence[Path] = (),
) -> tuple[str, str | None]:
    """Move one file from `source` to `target` values. Returns (ok|conflict|failed, error).

    The pseudo-field `path` is a rename; every other field is a tag. Tags are written first,
    at the file's current location, then the file is renamed, so an interruption between the
    two is repaired by simply running the same step again.
    """
    if _is_companion(path):
        dest = target.get("path")
        here = dest if dest and not os.path.exists(path) and os.path.exists(dest) else path
        if not dest or not os.path.exists(here):
            return "conflict", "file no longer exists"
        try:
            if backup is not None and here != dest:
                backup(Path(here))
        except OSError as exc:
            return "failed", str(exc)
        if here == dest:
            return "ok", None
        return _move_file(engine, here, dest, roots, indexed=False)

    tag_source = {k: v for k, v in source.items() if k != "path"}
    tag_target = {k: v for k, v in target.items() if k != "path"}
    dest = target.get("path")
    # A crash after the rename but before the item was marked: the file is already at `dest`.
    here = dest if dest and not os.path.exists(path) and os.path.exists(dest) else path

    if not os.path.exists(here):
        return "conflict", "file no longer exists"
    try:
        current = read_tags(Path(here)).model_dump()
    except (TagError, OSError) as exc:
        return "failed", f"cannot read file: {exc}"

    state = conflicts.classify(current, tag_source, tag_target)
    if state is conflicts.State.CONFLICT:
        return "conflict", conflicts.describe(current, tag_source)
    try:
        needs_write = state is conflicts.State.CLEAN and bool(tag_target)
        if backup is not None and (needs_write or here != dest and dest):
            backup(Path(here))  # a failed backup stops the write: better skipped than unprotected
        if needs_write:
            write_tags(Path(here), _as_patch(here, tag_target))
        if dest and here != dest:
            return _move_file(engine, here, dest, roots)
        with engine.begin() as conn:
            _refresh_index(conn, here)
    except (TagError, OSError) as exc:
        return "failed", str(exc)
    return "ok", None


def apply(
    engine: Engine,
    cs_id: int,
    *,
    read_only: bool = False,
    on_progress: ProgressFn | None = None,
    backup: BackupStore | None = None,
    roots: Sequence[Path] = (),
) -> RunResult:
    """Write the staged edits. Safe to call again after a partial run or a crash.
    With a `backup` store, each file is saved before it is rewritten. `roots` are the library
    roots, used to tidy up directories emptied by renames."""
    return _run(
        engine,
        cs_id,
        undo=False,
        read_only=read_only,
        on_progress=on_progress,
        backup=backup,
        roots=roots,
    )


def undo(
    engine: Engine,
    cs_id: int,
    *,
    read_only: bool = False,
    on_progress: ProgressFn | None = None,
    roots: Sequence[Path] = (),
) -> RunResult:
    """Restore the pre-image of every applied item whose file still holds our values."""
    return _run(engine, cs_id, undo=True, read_only=read_only, on_progress=on_progress, roots=roots)
