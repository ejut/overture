"""Repository for the tracks table (Core-level, batch oriented)."""

from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from sqlalchemy import Connection, bindparam, delete, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from overture.db.tables import Track

_CHUNK = 500


class IndexedRow(NamedTuple):
    id: int
    mtime_ns: int
    size: int
    device: int | None
    inode: int | None


_INDEX_COLS = (Track.path, Track.id, Track.mtime_ns, Track.size, Track.device, Track.inode)


def load_index(conn: Connection) -> dict[str, IndexedRow]:
    """path -> IndexedRow for every indexed track."""
    return {row[0]: IndexedRow(*row[1:]) for row in conn.execute(select(*_INDEX_COLS))}


def upsert_many(conn: Connection, rows: Sequence[dict[str, Any]]) -> None:
    if not rows:
        return
    stmt = insert(Track)
    update = {c: stmt.excluded[c] for c in rows[0] if c not in ("id", "path", "added_ns")}
    conn.execute(stmt.on_conflict_do_update(index_elements=["path"], set_=update), list(rows))


def rename_path(conn: Connection, old: str, new: str) -> None:
    """Point the row at `old` at `new`, keeping its id. A stale row already at `new` (a file
    that was deleted and not yet reconciled) is dropped first."""
    conn.execute(delete(Track).where(Track.path == new))
    conn.execute(update(Track).where(Track.path == old).values(path=new))


def delete_ids(conn: Connection, ids: Iterable[int]) -> None:
    pending = list(ids)
    for i in range(0, len(pending), _CHUNK):
        conn.execute(delete(Track).where(Track.id.in_(pending[i : i + _CHUNK])))


def load_index_for(
    conn: Connection, exact: Sequence[str], prefixes: Sequence[str]
) -> dict[str, IndexedRow]:
    """Like load_index, but only for the given paths and everything under the given folders."""
    out: dict[str, IndexedRow] = {}
    for i in range(0, len(exact), _CHUNK):
        rows = conn.execute(select(*_INDEX_COLS).where(Track.path.in_(exact[i : i + _CHUNK])))
        out.update({row[0]: IndexedRow(*row[1:]) for row in rows})
    for prefix in prefixes:
        stmt = select(*_INDEX_COLS).where(
            or_(
                Track.path == prefix,
                Track.path.startswith(prefix.rstrip("/") + "/", autoescape=True),
            )
        )
        out.update({row[0]: IndexedRow(*row[1:]) for row in conn.execute(stmt)})
    return out


def tags_for(conn: Connection, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for i in range(0, len(ids), _CHUNK):
        rows = conn.execute(select(Track.id, Track.tags).where(Track.id.in_(ids[i : i + _CHUNK])))
        out.update({id_: tags for id_, tags in rows})
    return out


def set_identity(conn: Connection, rows: Sequence[dict[str, Any]]) -> None:
    """rows: {"b_id", "b_device", "b_inode"}. Refreshes filesystem identity only."""
    if rows:
        conn.execute(
            update(Track)
            .where(Track.id == bindparam("b_id"))
            .values(device=bindparam("b_device"), inode=bindparam("b_inode")),
            list(rows),
        )


def move_rows(conn: Connection, rows: Sequence[dict[str, Any]]) -> None:
    """Re-point existing rows at their new path, keeping their id. mtime and size are left
    alone on purpose so the next ingest re-reads a file that also changed.
    rows: {"b_id", "b_path", "b_folder", "b_album_key", "b_device", "b_inode"}."""
    if rows:
        conn.execute(
            update(Track)
            .where(Track.id == bindparam("b_id"))
            .values(
                path=bindparam("b_path"),
                folder=bindparam("b_folder"),
                album_key=bindparam("b_album_key"),
                device=bindparam("b_device"),
                inode=bindparam("b_inode"),
            ),
            list(rows),
        )
