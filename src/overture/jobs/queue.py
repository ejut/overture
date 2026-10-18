"""Persistent job queue: enqueue with de-duplication, cancel, inspect."""

import threading
from typing import Any

from sqlalchemy import Engine

from overture.db.repositories import jobs as repo

# Set on enqueue so an idle worker in this process starts immediately instead of polling.
wake = threading.Event()


def enqueue(
    engine: Engine, kind: str, params: dict[str, Any] | None = None
) -> tuple[dict[str, Any], bool]:
    """Queue a job. If an identical job (same kind and params) is already queued or running,
    return that one instead. Returns (job, created)."""
    params = params or {}
    with engine.begin() as conn:
        for row in repo.active(conn, (kind,)):
            if row.params == params:
                return dict(row._mapping), False
        job_id = repo.create(conn, kind, params)
        job = dict(repo.get(conn, job_id)._mapping)  # type: ignore[union-attr]
    wake.set()
    return job, True


def get(engine: Engine, job_id: int) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = repo.get(conn, job_id)
    return dict(row._mapping) if row else None


def list_jobs(
    engine: Engine, *, before_id: int | None = None, limit: int = 50, active_only: bool = False
) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = repo.list_page(conn, before_id, limit, repo.ACTIVE if active_only else ())
    return [dict(r._mapping) for r in rows]


def cancel(engine: Engine, job_id: int) -> dict[str, Any] | None:
    with engine.begin() as conn:
        if repo.request_cancel(conn, job_id) is None:
            return None
    return get(engine, job_id)
