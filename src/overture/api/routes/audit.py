from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Engine, select

from overture.api.deps import current_user, engine_dep, require_admin, settings_dep
from overture.api.schemas import ChangesetOut, JobOut
from overture.audit.fixes import NoFixError, stage_fixes
from overture.audit.runner import check_infos
from overture.changes import engine as changes
from overture.config import Settings
from overture.db.repositories import audit as repo
from overture.db.tables import Track
from overture.jobs import queue

router = APIRouter(prefix="/audit", tags=["audit"], dependencies=[Depends(current_user)])

MAX_BULK_FIX = 20_000
MAX_ALBUMS = 5
MAX_FILES = 3


class CheckSummary(BaseModel):
    name: str
    title: str
    description: str
    fixable: bool
    counts: dict[str, int]
    total: int


class AuditSummary(BaseModel):
    checks: list[CheckSummary]
    dismissed: int
    last_run: datetime | None


class FindingAlbum(BaseModel):
    album_key: str
    album: str
    album_artist: str
    folder: str
    track_count: int  # how many of the finding's tracks belong to this album


class FindingOut(BaseModel):
    id: int
    check: str
    severity: str
    message: str
    track_ids: list[int]
    fixable: bool
    albums: list[FindingAlbum] = []  # the albums involved, largest first (at most MAX_ALBUMS)
    album_total: int = 0  # how many albums are involved in all
    files: list[str] = []  # file names, only when the finding is about a handful of tracks


class FindingPage(BaseModel):
    items: list[FindingOut]
    next_after: int | None


class BulkStage(BaseModel):
    check: str
    severity: str | None = None


def _finding(row: Any) -> FindingOut:
    return FindingOut(
        id=row.id,
        check=row.check_name,
        severity=row.severity,
        message=row.message,
        track_ids=row.track_ids,
        fixable=bool(row.fix),
    )


def _with_context(engine: Engine, rows: list[Any]) -> list[FindingOut]:
    """Findings plus the albums (and, for small ones, the files) their tracks belong to."""
    ids = sorted({i for r in rows for i in r.track_ids})
    info: dict[int, Any] = {}
    with engine.connect() as conn:
        for start in range(0, len(ids), 500):
            stmt = select(
                Track.id, Track.album_key, Track.album, Track.album_artist, Track.folder, Track.path
            ).where(Track.id.in_(ids[start : start + 500]))
            info.update({r.id: r for r in conn.execute(stmt)})
    out = []
    for row in rows:
        finding = _finding(row)
        tracks = [info[i] for i in row.track_ids if i in info]
        by_album: dict[str, FindingAlbum] = {}
        for t in tracks:
            seen = by_album.get(t.album_key)
            if seen is None:
                by_album[t.album_key] = FindingAlbum(
                    album_key=t.album_key,
                    album=t.album,
                    album_artist=t.album_artist,
                    folder=t.folder,
                    track_count=1,
                )
            else:
                seen.track_count += 1
        ranked = sorted(by_album.values(), key=lambda a: (-a.track_count, a.album))
        finding.albums = ranked[:MAX_ALBUMS]
        finding.album_total = len(ranked)
        if len(tracks) <= MAX_FILES:
            finding.files = [t.path.rsplit("/", 1)[-1] for t in tracks]
        out.append(finding)
    return out


def _stage(engine: Engine, settings: Settings, rows: list[Any], label: str) -> ChangesetOut:
    try:
        cs_id = stage_fixes(engine, rows, settings.library_roots, label=label)
        s = changes.summary(engine, cs_id)
    except NoFixError as exc:
        raise HTTPException(409, str(exc)) from exc
    except changes.StageError as exc:
        raise HTTPException(422, [{"path": p, "error": e} for p, e in exc.errors]) from exc
    return ChangesetOut(**s.__dict__)


@router.get("/summary", response_model=AuditSummary)
def summary(engine: Engine = Depends(engine_dep)) -> AuditSummary:
    """Open findings per check and severity, how many are dismissed, and when the audit last ran."""
    with engine.connect() as conn:
        counts = repo.counts(conn)
        dismissed = repo.dismissed_count(conn)
        last = repo.last_run(conn)
    per_check: dict[str, dict[str, int]] = {}
    for check, severity, n in counts:
        per_check.setdefault(check, {})[severity] = n
    checks = [
        CheckSummary(
            name=i.name,
            title=i.title,
            description=i.description,
            fixable=i.fixable,
            counts=per_check.get(i.name, {}),
            total=sum(per_check.get(i.name, {}).values()),
        )
        for i in check_infos()
    ]
    return AuditSummary(checks=checks, dismissed=dismissed, last_run=last)


@router.post("/run", response_model=JobOut, status_code=202, dependencies=[Depends(require_admin)])
def run(engine: Engine = Depends(engine_dep)) -> JobOut:
    """Queue an audit of the whole index (read-only; replaces the previous findings)."""
    job, _ = queue.enqueue(engine, "audit")
    return JobOut(**job)


@router.get("/findings", response_model=FindingPage)
def findings(
    check: str | None = None,
    severity: str | None = None,
    dismissed: bool = False,
    after: int = 0,
    limit: int = Query(100, ge=1, le=500),
    engine: Engine = Depends(engine_dep),
) -> FindingPage:
    """Findings of the last audit, filterable by check and severity (`dismissed=true` lists the
    dismissed ones)."""
    with engine.connect() as conn:
        rows = repo.list_page(
            conn, check=check, severity=severity, dismissed=dismissed, after_id=after, limit=limit
        )
    return FindingPage(
        items=_with_context(engine, rows), next_after=rows[-1].id if len(rows) == limit else None
    )


def _get(engine: Engine, finding_id: int) -> Any:
    with engine.connect() as conn:
        row = repo.get(conn, finding_id)
    if row is None:
        raise HTTPException(404, f"finding {finding_id} does not exist")
    return row


@router.post(
    "/findings/{finding_id}/dismiss", status_code=204, dependencies=[Depends(require_admin)]
)
def dismiss(finding_id: int, engine: Engine = Depends(engine_dep)) -> None:
    """Hide a finding; it stays hidden across audit runs."""
    row = _get(engine, finding_id)
    with engine.begin() as conn:
        repo.dismiss(conn, row.fingerprint)


@router.post(
    "/findings/{finding_id}/restore", status_code=204, dependencies=[Depends(require_admin)]
)
def restore(finding_id: int, engine: Engine = Depends(engine_dep)) -> None:
    """Show a dismissed finding again."""
    row = _get(engine, finding_id)
    with engine.begin() as conn:
        repo.restore(conn, row.fingerprint)


@router.post(
    "/findings/{finding_id}/stage",
    response_model=ChangesetOut,
    status_code=201,
    dependencies=[Depends(require_admin)],
)
def stage_one(
    finding_id: int,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> ChangesetOut:
    """Stage the suggested fix for one finding as a changeset (nothing is written yet)."""
    row = _get(engine, finding_id)
    return _stage(engine, settings, [row], f"Fix: {row.message[:60]}")


@router.post(
    "/stage", response_model=ChangesetOut, status_code=201, dependencies=[Depends(require_admin)]
)
def stage_check(
    body: BulkStage,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> ChangesetOut:
    """Stage the suggested fixes of every open finding of one check as a single changeset."""
    with engine.connect() as conn:
        rows = repo.fixable_for_check(conn, body.check, body.severity, MAX_BULK_FIX)
    return _stage(engine, settings, rows, f"Fix all: {body.check}")
