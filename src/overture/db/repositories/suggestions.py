"""Repository for MusicBrainz suggestions (Core-level)."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, Row, func, insert, select, update

from overture.db.tables import EnrichSuggestion


def known_album_keys(conn: Connection) -> set[str]:
    """Albums that already have a suggestion, whatever its status (do not look them up again)."""
    return {k for (k,) in conn.execute(select(EnrichSuggestion.album_key))}


def add(conn: Connection, **values: Any) -> None:
    conn.execute(insert(EnrichSuggestion).values(**values))


def list_page(conn: Connection, *, status: str, after_id: int, limit: int) -> list[Row[Any]]:
    stmt = (
        select(EnrichSuggestion)
        .where(EnrichSuggestion.status == status, EnrichSuggestion.id > after_id)
        .order_by(EnrichSuggestion.id)
        .limit(limit)
    )
    return list(conn.execute(stmt))


def get_many(conn: Connection, ids: Sequence[int], status: str = "open") -> list[Row[Any]]:
    stmt = select(EnrichSuggestion).where(
        EnrichSuggestion.id.in_(list(ids)), EnrichSuggestion.status == status
    )
    return list(conn.execute(stmt))


def counts(conn: Connection) -> dict[str, int]:
    rows = conn.execute(
        select(EnrichSuggestion.status, func.count()).group_by(EnrichSuggestion.status)
    )
    return {s: n for s, n in rows}


def set_status(conn: Connection, ids: Sequence[int], status: str) -> None:
    conn.execute(
        update(EnrichSuggestion).where(EnrichSuggestion.id.in_(list(ids))).values(status=status)
    )
