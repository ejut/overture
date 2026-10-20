"""Repository for audit findings and dismissals (Core-level)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, bindparam, delete, func, insert, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from overture.db.tables import AuditDismissed, AuditFinding, Job

_CHUNK = 500


def _visible(dismissed: bool) -> Any:
    ignored = select(AuditDismissed.fingerprint)
    return (
        AuditFinding.fingerprint.in_(ignored)
        if dismissed
        else AuditFinding.fingerprint.not_in(ignored)
    )


def replace_findings(conn: Connection, rows: Sequence[dict[str, Any]]) -> None:
    conn.execute(delete(AuditFinding))
    for i in range(0, len(rows), _CHUNK):
        conn.execute(insert(AuditFinding), list(rows[i : i + _CHUNK]))


def counts(conn: Connection) -> list[tuple[str, str, int]]:
    """(check, severity, n) for findings that are not dismissed."""
    stmt = (
        select(AuditFinding.check_name, AuditFinding.severity, func.count())
        .where(_visible(False))
        .group_by(AuditFinding.check_name, AuditFinding.severity)
    )
    return [(c, s, n) for c, s, n in conn.execute(stmt)]


def dismissed_count(conn: Connection) -> int:
    stmt = select(func.count()).select_from(AuditFinding).where(_visible(True))
    return int(conn.execute(stmt).scalar_one())


def list_page(
    conn: Connection,
    *,
    check: str | None,
    severity: str | None,
    dismissed: bool,
    after_id: int,
    limit: int,
) -> list[Row[Any]]:
    stmt = (
        select(AuditFinding)
        .where(AuditFinding.id > after_id, _visible(dismissed))
        .order_by(AuditFinding.id)
        .limit(limit)
    )
    if check:
        stmt = stmt.where(AuditFinding.check_name == check)
    if severity:
        stmt = stmt.where(AuditFinding.severity == severity)
    return list(conn.execute(stmt))


def get(conn: Connection, finding_id: int) -> Row[Any] | None:
    return conn.execute(select(AuditFinding).where(AuditFinding.id == finding_id)).first()


def fixable_for_check(
    conn: Connection, check: str, severity: str | None, limit: int
) -> list[Row[Any]]:
    stmt = (
        select(AuditFinding)
        .where(
            AuditFinding.check_name == check,
            AuditFinding.fix.is_not(None),
            _visible(False),
        )
        .order_by(AuditFinding.id)
        .limit(limit)
    )
    if severity:
        stmt = stmt.where(AuditFinding.severity == severity)
    return list(conn.execute(stmt))


def dismiss(conn: Connection, fingerprint: str) -> None:
    conn.execute(
        sqlite_insert(AuditDismissed).values(fingerprint=fingerprint).on_conflict_do_nothing()
    )


def restore(conn: Connection, fingerprint: str) -> None:
    conn.execute(delete(AuditDismissed).where(AuditDismissed.fingerprint == fingerprint))


def last_run(conn: Connection) -> datetime | None:
    stmt = select(func.max(Job.finished_at)).where(Job.kind == "audit", Job.status == "succeeded")
    return conn.execute(stmt).scalar()


def for_tracks(conn: Connection, track_ids: Sequence[int]) -> list[Row[Any]]:
    """Open (not dismissed) findings that mention at least one of the tracks."""
    if not track_ids:
        return []
    hit = text(
        "SELECT f.id FROM audit_findings f WHERE EXISTS "
        "(SELECT 1 FROM json_each(f.track_ids) j WHERE j.value IN :ids)"
    ).bindparams(bindparam("ids", expanding=True))
    found = [r[0] for r in conn.execute(hit, {"ids": list(track_ids)})]
    stmt = (
        select(AuditFinding)
        .where(AuditFinding.id.in_(found), _visible(False))
        .order_by(AuditFinding.id)
    )
    return list(conn.execute(stmt))


def delete_findings(conn: Connection, finding_ids: Sequence[int]) -> None:
    for i in range(0, len(finding_ids), _CHUNK):
        conn.execute(delete(AuditFinding).where(AuditFinding.id.in_(finding_ids[i : i + _CHUNK])))


def open_for_check(conn: Connection, check: str, limit: int) -> list[Row[Any]]:
    stmt = (
        select(AuditFinding)
        .where(AuditFinding.check_name == check, _visible(False))
        .order_by(AuditFinding.id)
        .limit(limit)
    )
    return list(conn.execute(stmt))
