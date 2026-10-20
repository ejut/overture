"""Moving files out of the library into a trash folder, and back.

Nothing is deleted when a duplicate is removed: the file is moved to
`<trash>/<batch>/<original path>` and a row in `trashed_files` remembers where it came from, so
the removal can be undone until the trash is emptied."""

import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Engine, insert, select, update
from sqlalchemy.orm import Session

from overture.db.repositories import tracks as tracks_repo
from overture.db.tables import Track, TrashedFile
from overture.security.paths import resolve_in_roots


class TrashError(Exception):
    pass


@dataclass
class TrashResult:
    batch: str
    moved: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)


def check_location(trash: Path, roots: list[Path]) -> None:
    """The trash must not be inside the library: it would be scanned as music again."""
    resolved = trash.resolve()
    for root in roots:
        if resolved.is_relative_to(root.resolve()):
            raise TrashError(f"the trash folder {trash} is inside the library folder {root}")


def _move(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise TrashError(f"{dest} already exists")
    try:
        os.rename(src, dest)  # same filesystem: atomic
        return
    except OSError:
        pass
    partial = dest.with_name(dest.name + ".partial")
    shutil.copy2(src, partial)
    if partial.stat().st_size != src.stat().st_size:
        partial.unlink(missing_ok=True)
        raise TrashError("the copy to the trash folder is incomplete; the original was kept")
    os.replace(partial, dest)
    src.unlink()


def move_to_trash(
    engine: Engine,
    track_ids: list[int],
    roots: list[Path],
    trash: Path,
    *,
    label: str,
) -> TrashResult:
    """Move the files of these indexed tracks into the trash and drop them from the index."""
    check_location(trash, roots)
    result = TrashResult(batch=uuid.uuid4().hex[:12])
    with Session(engine) as session:
        rows = session.execute(select(Track.id, Track.path).where(Track.id.in_(track_ids))).all()
    done_ids = []
    for track_id, path in rows:
        try:
            src = resolve_in_roots(path, roots)
            if not src.is_file():
                raise TrashError("the file is not there any more")
            dest = trash / result.batch / str(src).lstrip(os.sep)
            size = src.stat().st_size
            _move(src, dest)
        except (TrashError, OSError, ValueError) as exc:
            result.errors.append((path, str(exc)))
            continue
        with engine.begin() as conn:
            conn.execute(
                insert(TrashedFile).values(
                    batch=result.batch,
                    label=label,
                    path=str(src),
                    trash_path=str(dest),
                    size=size,
                )
            )
        result.moved.append(str(src))
        done_ids.append(track_id)
    if done_ids:
        with engine.begin() as conn:
            tracks_repo.delete_ids(conn, done_ids)
    return result


def restore_batch(
    engine: Engine, batch: str, roots: list[Path]
) -> tuple[list[str], list[tuple[str, str]]]:
    """Move a batch back to where it came from. Returns (restored paths, (path, reason) errors)."""
    restored: list[str] = []
    errors: list[tuple[str, str]] = []
    with Session(engine) as session:
        items = list(
            session.scalars(
                select(TrashedFile).where(
                    TrashedFile.batch == batch, TrashedFile.status == "trashed"
                )
            )
        )
    for item in items:
        try:
            dest = resolve_in_roots(item.path, roots)
            if dest.exists():
                raise TrashError("a file already exists at the original location")
            src = Path(item.trash_path)
            if not src.is_file():
                raise TrashError("the file is no longer in the trash folder")
            _move(src, dest)
        except (TrashError, OSError, ValueError) as exc:
            errors.append((item.path, str(exc)))
            continue
        with engine.begin() as conn:
            conn.execute(
                update(TrashedFile).where(TrashedFile.id == item.id).values(status="restored")
            )
        restored.append(item.path)
    return restored, errors


def purge_batch(engine: Engine, batch: str) -> int:
    """Delete a batch's files for good. Returns how many were removed."""
    with Session(engine) as session:
        items = list(
            session.scalars(
                select(TrashedFile).where(
                    TrashedFile.batch == batch, TrashedFile.status == "trashed"
                )
            )
        )
    count = 0
    for item in items:
        Path(item.trash_path).unlink(missing_ok=True)
        with engine.begin() as conn:
            conn.execute(
                update(TrashedFile).where(TrashedFile.id == item.id).values(status="purged")
            )
        count += 1
    return count
