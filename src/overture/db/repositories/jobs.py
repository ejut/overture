"""Repository for the jobs table (Core-level)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Row, delete, insert, select, update

from overture.db.tables import Job

ACTIVE = ("queued", "running")
TERMINAL = ("succeeded", "failed", "cancelled")


def _now() -> datetime:
    return datetime.now(UTC)


def create(conn: Connection, kind: str, params: dict[str, Any]) -> int:
    return int(conn.execute(insert(Job).values(kind=kind, params=params)).inserted_primary_key[0])  # type: ignore[index]


def get(conn: Connection, job_id: int) -> Row[Any] | None:
    return conn.execute(select(Job).where(Job.id == job_id)).first()


def list_page(
    conn: Connection, before_id: int | None, limit: int, statuses: tuple[str, ...] = ()
) -> list[Row[Any]]:
    stmt = select(Job).order_by(Job.id.desc()).limit(limit)
    if before_id is not None:
        stmt = stmt.where(Job.id < before_id)
    if statuses:
        stmt = stmt.where(Job.status.in_(statuses))
    return list(conn.execute(stmt))


def active(conn: Connection, kinds: tuple[str, ...]) -> list[Row[Any]]:
    stmt = select(Job).where(Job.status.in_(ACTIVE), Job.kind.in_(kinds)).order_by(Job.id)
    return list(conn.execute(stmt))


def claim_next(conn: Connection) -> Row[Any] | None:
    """Atomically move the oldest queued job to running."""
    while True:
        row = conn.execute(
            select(Job).where(Job.status == "queued").order_by(Job.id).limit(1)
        ).first()
        if row is None:
            return None
        claimed = conn.execute(
            update(Job)
            .where(Job.id == row.id, Job.status == "queued")
            .values(
                status="running", started_at=_now(), attempts=Job.attempts + 1, progress=0, total=0
            )
        )
        if claimed.rowcount:
            return get(conn, row.id)


def set_progress(conn: Connection, job_id: int, done: int, total: int) -> bool:
    """Record progress; returns whether cancellation has been requested."""
    conn.execute(update(Job).where(Job.id == job_id).values(progress=done, total=total))
    return bool(conn.execute(select(Job.cancel_requested).where(Job.id == job_id)).scalar())


def finish(
    conn: Connection,
    job_id: int,
    status: str,
    *,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status=status, result=result, error=error, finished_at=_now())
    )


def request_cancel(conn: Connection, job_id: int) -> str | None:
    """Cancel a queued job outright, or flag a running one. Returns the resulting status."""
    row = get(conn, job_id)
    if row is None:
        return None
    if row.status == "queued":
        finish(conn, job_id, "cancelled")
    elif row.status == "running":
        conn.execute(update(Job).where(Job.id == job_id).values(cancel_requested=True))
    return str(get(conn, job_id).status)  # type: ignore[union-attr]


def recover_interrupted(conn: Connection, max_attempts: int) -> int:
    """Requeue jobs left running by a crash (tasks are idempotent), unless retried too often."""
    stuck = list(conn.execute(select(Job.id, Job.attempts).where(Job.status == "running")))
    for job_id, attempts in stuck:
        if attempts >= max_attempts:
            finish(conn, job_id, "failed", error="interrupted by restart too many times")
        else:
            conn.execute(
                update(Job).where(Job.id == job_id).values(status="queued", cancel_requested=False)
            )
    return len(stuck)


def prune_finished(conn: Connection, keep: int = 500) -> int:
    """Delete the oldest finished jobs beyond the newest `keep` (history is for diagnosis)."""
    cutoff = conn.execute(
        select(Job.id).where(Job.status.in_(TERMINAL)).order_by(Job.id.desc()).offset(keep).limit(1)
    ).scalar()
    if cutoff is None:
        return 0
    deleted = conn.execute(delete(Job).where(Job.status.in_(TERMINAL), Job.id <= cutoff))
    return int(deleted.rowcount)
