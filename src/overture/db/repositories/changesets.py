"""Repository for changesets and their items (Core-level)."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Row, bindparam, delete, func, insert, or_, select, update

from overture.db.tables import Changeset, ChangesetItem

_CHUNK = 500


def create(conn: Connection, label: str, items: Sequence[dict[str, Any]]) -> int:
    cs_id = conn.execute(insert(Changeset).values(label=label)).inserted_primary_key[0]  # type: ignore[index]
    for i in range(0, len(items), _CHUNK):
        chunk = [{**item, "changeset_id": cs_id} for item in items[i : i + _CHUNK]]
        conn.execute(insert(ChangesetItem), chunk)
    return int(cs_id)


def get(conn: Connection, cs_id: int) -> Row[Any] | None:
    return conn.execute(select(Changeset).where(Changeset.id == cs_id)).first()


def list_page(
    conn: Connection, before_id: int | None, limit: int, statuses: Sequence[str] = ()
) -> list[Row[Any]]:
    stmt = select(Changeset).order_by(Changeset.id.desc()).limit(limit)
    if statuses:
        stmt = stmt.where(Changeset.status.in_(statuses))
    if before_id is not None:
        stmt = stmt.where(Changeset.id < before_id)
    return list(conn.execute(stmt))


def status_counts(conn: Connection) -> dict[str, int]:
    """How many changesets are in each status."""
    rows = conn.execute(select(Changeset.status, func.count()).group_by(Changeset.status))
    return {status: n for status, n in rows}


def counts(conn: Connection, cs_id: int) -> dict[str, int]:
    rows = conn.execute(
        select(ChangesetItem.status, func.count())
        .where(ChangesetItem.changeset_id == cs_id)
        .group_by(ChangesetItem.status)
    )
    return {status: n for status, n in rows}


def counts_for(conn: Connection, cs_ids: Sequence[int]) -> dict[int, dict[str, int]]:
    out: dict[int, dict[str, int]] = {i: {} for i in cs_ids}
    rows = conn.execute(
        select(ChangesetItem.changeset_id, ChangesetItem.status, func.count())
        .where(ChangesetItem.changeset_id.in_(list(cs_ids)))
        .group_by(ChangesetItem.changeset_id, ChangesetItem.status)
    )
    for cs_id, status, n in rows:
        out[cs_id][status] = n
    return out


def items_page(
    conn: Connection, cs_id: int, *, after_id: int, limit: int, statuses: Sequence[str] = ()
) -> list[Row[Any]]:
    stmt = (
        select(ChangesetItem)
        .where(ChangesetItem.changeset_id == cs_id, ChangesetItem.id > after_id)
        .order_by(ChangesetItem.id)
        .limit(limit)
    )
    if statuses:
        stmt = stmt.where(ChangesetItem.status.in_(statuses))
    return list(conn.execute(stmt))


def set_item(conn: Connection, item_id: int, status: str, error: str | None = None) -> None:
    conn.execute(
        update(ChangesetItem).where(ChangesetItem.id == item_id).values(status=status, error=error)
    )


def set_status(conn: Connection, cs_id: int, status: str) -> None:
    conn.execute(
        update(Changeset)
        .where(Changeset.id == cs_id)
        .values(status=status, updated_at=datetime.now(UTC))
    )


def delete_changeset(conn: Connection, cs_id: int) -> None:
    conn.execute(delete(Changeset).where(Changeset.id == cs_id))


# Items whose path still matters: waiting to be applied, or applied and possibly to be undone.
_LIVE = ("pending", "conflict", "failed", "applied", "undo_conflict")


def remap_paths(conn: Connection, moves: Mapping[str, str]) -> None:
    """Follow files that were moved or renamed so staged edits and undo still find them."""
    pairs = [{"b_old": old, "b_new": new} for old, new in moves.items()]
    for i in range(0, len(pairs), _CHUNK):
        conn.execute(
            update(ChangesetItem)
            .where(
                ChangesetItem.path == bindparam("b_old"),
                or_(*[ChangesetItem.status == s for s in _LIVE]),  # IN() can't be executemany'd
            )
            .values(path=bindparam("b_new")),
            pairs[i : i + _CHUNK],
        )
