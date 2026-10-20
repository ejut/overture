from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Engine

from overture.api.deps import current_user, engine_dep, require_admin, settings_dep
from overture.api.schemas import (
    ChangesetOut,
    ItemPageOut,
    JobOut,
    StageIn,
)
from overture.changes import engine as changes
from overture.config import Settings
from overture.domain.models import TagPatch
from overture.jobs import queue

router = APIRouter(prefix="/changesets", tags=["changesets"], dependencies=[Depends(current_user)])

_STATUS = {
    changes.NotFoundError: 404,
    changes.StateError: 409,
    changes.ReadOnlyError: 403,
}


def _http(exc: changes.ChangesetError) -> HTTPException:
    if isinstance(exc, changes.StageError):
        detail: Any = [{"path": p, "error": e} for p, e in exc.errors]
        return HTTPException(422, detail)
    return HTTPException(_STATUS.get(type(exc), 400), str(exc))


def _out(s: changes.Summary) -> ChangesetOut:
    return ChangesetOut(**s.__dict__)


@router.post(
    "", dependencies=[Depends(require_admin)], response_model=ChangesetOut, status_code=201
)
def stage(
    body: StageIn, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> ChangesetOut:
    """Validate tag patches against the index and store them as a changeset. All or nothing (HTTP
    422 lists every rejected patch)."""
    patches = [TagPatch(path=Path(p.path), set=p.set, clear=p.clear) for p in body.patches]
    try:
        cs_id = changes.stage(engine, patches, settings.library_roots, label=body.label)
        return _out(changes.summary(engine, cs_id))
    except changes.ChangesetError as exc:
        raise _http(exc) from exc


@router.get("", response_model=list[ChangesetOut])
def list_changesets(
    before_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    status: list[str] = Query([], description="only these statuses (repeat the parameter)"),
    engine: Engine = Depends(engine_dep),
) -> list[ChangesetOut]:
    """Changesets, newest first, with per-status item counts."""
    found = changes.list_changesets(engine, before_id=before_id, limit=limit, statuses=status)
    return [_out(s) for s in found]


@router.get("/counts", response_model=dict[str, int])
def changeset_counts(engine: Engine = Depends(engine_dep)) -> dict[str, int]:
    """How many changesets are staged, applied, partial or undone (none absent)."""
    return changes.status_counts(engine)


@router.get("/{cs_id}", response_model=ChangesetOut)
def get_changeset(cs_id: int, engine: Engine = Depends(engine_dep)) -> ChangesetOut:
    """One changeset with its status and item counts."""
    try:
        return _out(changes.summary(engine, cs_id))
    except changes.ChangesetError as exc:
        raise _http(exc) from exc


@router.get("/{cs_id}/items", response_model=ItemPageOut)
def items(
    cs_id: int,
    after: int = 0,
    limit: int = Query(100, ge=1, le=500),
    status: list[str] = Query(default=[]),
    engine: Engine = Depends(engine_dep),
) -> ItemPageOut:
    """The changeset's items (old and new values per file), keyset-paginated by `after`; filter
    with `status`."""
    try:
        rows = changes.preview(engine, cs_id, after_id=after, limit=limit, statuses=status)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc
    return ItemPageOut(
        items=[r._mapping for r in rows],
        next_after=rows[-1].id if len(rows) == limit else None,
    )


def _enqueue(cs_id: int, kind: str, *, undo: bool, engine: Engine, settings: Settings) -> JobOut:
    try:
        changes.preflight(engine, cs_id, undo=undo, read_only=settings.read_only)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc
    job, _ = queue.enqueue(engine, kind, {"changeset_id": cs_id})
    return JobOut(**job)


@router.post(
    "/{cs_id}/apply", dependencies=[Depends(require_admin)], response_model=JobOut, status_code=202
)
def apply(
    cs_id: int, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> JobOut:
    """Queue the apply; follow it at /api/jobs/{id}."""
    return _enqueue(cs_id, "apply_changeset", undo=False, engine=engine, settings=settings)


@router.post(
    "/{cs_id}/undo", dependencies=[Depends(require_admin)], response_model=JobOut, status_code=202
)
def undo(
    cs_id: int, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> JobOut:
    """Queue the undo of every applied item; follow it at /api/jobs/{id}."""
    return _enqueue(cs_id, "undo_changeset", undo=True, engine=engine, settings=settings)


@router.delete("/{cs_id}", dependencies=[Depends(require_admin)], status_code=204)
def discard(cs_id: int, engine: Engine = Depends(engine_dep)) -> None:
    """Delete a changeset that has not written anything."""
    try:
        changes.discard(engine, cs_id)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc
