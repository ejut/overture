"""Repository for the tracks table (Core-level, batch oriented)."""

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import Connection, delete, select
from sqlalchemy.dialects.sqlite import insert

from overture.db.tables import Track

_CHUNK = 500


def load_index(conn: Connection) -> dict[str, tuple[int, int, int]]:
    """path -> (id, mtime_ns, size) for every indexed track."""
    rows = conn.execute(select(Track.path, Track.id, Track.mtime_ns, Track.size))
    return {path: (id_, mtime, size) for path, id_, mtime, size in rows}


def upsert_many(conn: Connection, rows: Sequence[dict[str, Any]]) -> None:
    if not rows:
        return
    stmt = insert(Track)
    update = {c: stmt.excluded[c] for c in rows[0] if c not in ("id", "path")}
    conn.execute(stmt.on_conflict_do_update(index_elements=["path"], set_=update), list(rows))


def delete_ids(conn: Connection, ids: Iterable[int]) -> None:
    pending = list(ids)
    for i in range(0, len(pending), _CHUNK):
        conn.execute(delete(Track).where(Track.id.in_(pending[i : i + _CHUNK])))
