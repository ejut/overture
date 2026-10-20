import os
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from overture.api.deps import engine_dep, require_admin, settings_dep
from overture.config import Settings
from overture.db.tables import Job, Track
from overture.integrations.navidrome import NavidromeClient

router = APIRouter(tags=["system"], dependencies=[Depends(require_admin)])


class RootStatus(BaseModel):
    path: str
    exists: bool
    tracks: int


class ScanSummary(BaseModel):
    job_id: int
    full: bool
    status: str
    finished_at: datetime | None
    added: int = 0
    updated: int = 0
    removed: int = 0
    moved: int = 0
    error_count: int = 0


class SystemStatus(BaseModel):
    version: str
    read_only: bool
    auth_enabled: bool
    roots: list[RootStatus]
    tracks: int
    database_path: str
    database_bytes: int
    schema_revision: str | None
    watcher: str  # "off", "events" or "polling"
    scan_on_startup: bool
    scan_workers: int
    full_scan_interval_minutes: int
    last_scan: ScanSummary | None
    last_full_scan: ScanSummary | None
    active_jobs: int
    backup_dir: str | None
    backup_keep_days: int | None
    musicbrainz_configured: bool
    musicbrainz_user_agent: str
    navidrome_url: str | None
    navidrome_configured: bool


def _version() -> str:
    try:
        return version("overture")
    except PackageNotFoundError:
        return "unknown"


def _last_scan(session: Session, *, full: bool) -> ScanSummary | None:
    stmt = select(Job).where(Job.kind == "scan", Job.status.in_(("succeeded", "failed")))
    if full:
        stmt = stmt.where(func.json_extract(Job.params, "$.full") == 1)
    job = session.scalars(stmt.order_by(Job.id.desc()).limit(1)).first()
    if job is None:
        return None
    result = job.result or {}
    return ScanSummary(
        job_id=job.id,
        full=bool(job.params.get("full")),
        status=job.status,
        finished_at=job.finished_at,
        **{
            k: int(result.get(k, 0))
            for k in ("added", "updated", "removed", "moved", "error_count")
        },
    )


@router.get("/system", response_model=SystemStatus)
def system_status(
    engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> SystemStatus:
    """Configuration and health of this installation (administrators only). Never includes
    passwords."""
    with Session(engine) as session:
        roots = []
        for root in settings.library_roots:
            prefix = str(root).rstrip("/") + "/"
            count = session.scalar(
                select(func.count()).where(Track.path.startswith(prefix, autoescape=True))
            )
            roots.append(RootStatus(path=str(root), exists=root.is_dir(), tracks=count or 0))
        total = session.scalar(select(func.count()).select_from(Track)) or 0
        revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        active = session.scalar(select(func.count()).where(Job.status.in_(("queued", "running"))))
        last = _last_scan(session, full=False)
        last_full = _last_scan(session, full=True)

    db = Path(settings.db_path)
    ua = settings.musicbrainz_user_agent
    return SystemStatus(
        version=_version(),
        read_only=settings.read_only,
        auth_enabled=settings.auth_enabled,
        roots=roots,
        tracks=total,
        database_path=str(db),
        database_bytes=os.path.getsize(db) if db.exists() else 0,
        schema_revision=revision,
        watcher=("polling" if settings.watch_force_polling else "events")
        if settings.watch_enabled
        else "off",
        scan_on_startup=settings.scan_on_startup,
        scan_workers=settings.scan_workers,
        full_scan_interval_minutes=settings.full_scan_interval_minutes,
        last_scan=last,
        last_full_scan=last_full,
        active_jobs=active or 0,
        backup_dir=str(settings.backup_dir) if settings.backup_dir else None,
        backup_keep_days=settings.backup_keep_days if settings.backup_dir else None,
        musicbrainz_configured=("@" in ua or "http" in ua) and "you@example.com" not in ua,
        musicbrainz_user_agent=ua,
        navidrome_url=settings.navidrome_url,
        navidrome_configured=NavidromeClient.from_settings(settings) is not None,
    )
