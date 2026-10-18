"""Repository for changesets and their items (Core-level)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update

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


def list_page(conn: Connection, before_id: int | None, limit: int) -> list[Row[Any]]:
    stmt = select(Changeset).order_by(Changeset.id.desc()).limit(limit)
    if before_id is not None:
        stmt = stmt.where(Changeset.id < before_id)
    return list(conn.execute(stmt))


def counts(conn: Connection, cs_id: int) -> dict[str, int]:
    rows = conn.execute(
        select(ChangesetItem.status, func.count())
        .where(ChangesetItem.changeset_id == cs_id)
        .group_by(ChangesetItem.status)
    )
    return {status: n for status, n in rows}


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
