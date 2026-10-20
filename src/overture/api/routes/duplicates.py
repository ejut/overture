from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from overture.api.deps import current_user, engine_dep, require_admin, session_dep, settings_dep
from overture.config import Settings
from overture.db.repositories import audit as audit_repo
from overture.db.tables import TrashedFile
from overture.jobs import queue
from overture.library import duplicates as dup
from overture.library import trash

router = APIRouter(tags=["duplicates"], dependencies=[Depends(current_user)])

MAX_RESOLVE_ALL = 5000


class CopyOut(BaseModel):
    id: int
    path: str
    format: str
    size: int
    length_s: float | None
    bitrate: int | None
    tag_count: int
    has_cover: bool
    added_ns: int | None
    mtime_ns: int
    title: str
    artist: str
    album: str
    track_number: int | None


class CompareOut(BaseModel):
    finding_id: int
    message: str
    copies: list[CopyOut]
    suggested_keep: int | None


class ResolveIn(BaseModel):
    keep_id: int


class TrashResultOut(BaseModel):
    batch: str
    moved: int
    errors: list[dict[str, str]]


class ResolveAllOut(TrashResultOut):
    findings: int  # duplicate groups handled


class TrashFileOut(BaseModel):
    path: str
    size: int


class TrashBatchOut(BaseModel):
    batch: str
    created_at: datetime
    label: str
    files: list[TrashFileOut]


class RestoreOut(BaseModel):
    restored: int
    errors: list[dict[str, str]]


def _writable(settings: Settings) -> None:
    if settings.read_only:
        raise HTTPException(409, "Overture is in read-only mode")


def _errors(errors: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"path": p, "error": e} for p, e in errors]


def _finding(engine: Engine, finding_id: int) -> object:
    with engine.connect() as conn:
        row = audit_repo.get(conn, finding_id)
    if row is None or row.check_name != "duplicates":
        raise HTTPException(404, f"duplicate group {finding_id} does not exist")
    return row


def _notify(request: Request) -> None:
    request.app.state.navidrome.request()


@router.get("/duplicates/{finding_id}", response_model=CompareOut)
def compare(
    finding_id: int, engine: Engine = Depends(engine_dep), session: Session = Depends(session_dep)
) -> CompareOut:
    """The copies of one duplicated track side by side, with a suggestion for the one to keep
    (lossless first, then bitrate, tag completeness and cover, then the oldest file)."""
    row = _finding(engine, finding_id)
    copies = dup.describe(session, row.track_ids)  # type: ignore[attr-defined]
    return CompareOut(
        finding_id=finding_id,
        message=row.message,  # type: ignore[attr-defined]
        copies=[CopyOut(**asdict(c)) for c in copies],
        suggested_keep=dup.suggest_keep(copies) if len(copies) > 1 else None,
    )


@router.post(
    "/duplicates/resolve-all",
    response_model=ResolveAllOut,
    dependencies=[Depends(require_admin)],
)
def resolve_all(
    request: Request,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> ResolveAllOut:
    """Keep the suggested copy of every open duplicate group and move the others to the trash
    (one batch, restorable)."""
    _writable(settings)
    with engine.connect() as conn:
        rows = audit_repo.open_for_check(conn, "duplicates", MAX_RESOLVE_ALL)
    doomed: list[int] = []
    handled: list[int] = []
    with Session(engine) as session:
        for row in rows:
            copies = dup.describe(session, row.track_ids)
            if len(copies) < 2:
                continue
            keep = dup.suggest_keep(copies)
            doomed += [c.id for c in copies if c.id != keep]
            handled.append(row.id)
    return _trash(request, engine, settings, doomed, handled, "Duplicates: kept the suggested copy")


def _trash(
    request: Request,
    engine: Engine,
    settings: Settings,
    track_ids: list[int],
    finding_ids: list[int],
    label: str,
) -> ResolveAllOut:
    try:
        result = trash.move_to_trash(
            engine, track_ids, settings.library_roots, settings.trash_path, label=label
        )
    except trash.TrashError as exc:
        raise HTTPException(409, str(exc)) from exc
    if result.moved:
        if not result.errors:
            with engine.begin() as conn:
                audit_repo.delete_findings(conn, finding_ids)
        _notify(request)
    return ResolveAllOut(
        batch=result.batch,
        moved=len(result.moved),
        errors=_errors(result.errors),
        findings=len(finding_ids),
    )


@router.post(
    "/duplicates/{finding_id}/resolve",
    response_model=TrashResultOut,
    dependencies=[Depends(require_admin)],
)
def resolve(
    finding_id: int,
    body: ResolveIn,
    request: Request,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> TrashResultOut:
    """Keep one copy and move the other copies to the trash (restorable)."""
    _writable(settings)
    row = _finding(engine, finding_id)
    ids: list[int] = row.track_ids  # type: ignore[attr-defined]
    if body.keep_id not in ids:
        raise HTTPException(422, "keep_id is not one of the copies")
    out = _trash(
        request,
        engine,
        settings,
        [i for i in ids if i != body.keep_id],
        [finding_id],
        f"Duplicates: {row.message}",  # type: ignore[attr-defined]
    )
    return TrashResultOut(batch=out.batch, moved=out.moved, errors=out.errors)


@router.get("/trash", response_model=list[TrashBatchOut])
def list_trash(engine: Engine = Depends(engine_dep)) -> list[TrashBatchOut]:
    """Removals whose files are still in the trash, newest first."""
    with Session(engine) as session:
        batches = session.execute(
            select(TrashedFile.batch, func.min(TrashedFile.created_at))
            .where(TrashedFile.status == "trashed")
            .group_by(TrashedFile.batch)
            .order_by(func.min(TrashedFile.created_at).desc())
            .limit(100)
        ).all()
        out = []
        for batch, created in batches:
            files = list(
                session.scalars(
                    select(TrashedFile)
                    .where(TrashedFile.batch == batch, TrashedFile.status == "trashed")
                    .order_by(TrashedFile.path)
                )
            )
            out.append(
                TrashBatchOut(
                    batch=batch,
                    created_at=created,
                    label=files[0].label,
                    files=[TrashFileOut(path=f.path, size=f.size) for f in files],
                )
            )
    return out


@router.post(
    "/trash/{batch}/restore", response_model=RestoreOut, dependencies=[Depends(require_admin)]
)
def restore(
    batch: str,
    request: Request,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> RestoreOut:
    """Move a removal's files back where they were; the library re-indexes them."""
    _writable(settings)
    restored, errors = trash.restore_batch(engine, batch, settings.library_roots)
    if restored:
        queue.enqueue(engine, "reconcile", {"paths": restored})
        _notify(request)
    return RestoreOut(restored=len(restored), errors=_errors(errors))


@router.delete("/trash/{batch}", dependencies=[Depends(require_admin)])
def empty(batch: str, engine: Engine = Depends(engine_dep)) -> dict[str, int]:
    """Delete a removal's files for good. This cannot be undone."""
    return {"deleted": trash.purge_batch(engine, batch)}
