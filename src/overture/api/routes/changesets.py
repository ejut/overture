from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Engine

from overture.api.deps import engine_dep, settings_dep
from overture.api.schemas import (
    ChangesetOut,
    ItemPageOut,
    RunOut,
    StageIn,
)
from overture.changes import engine as changes
from overture.config import Settings
from overture.domain.models import TagPatch

router = APIRouter(prefix="/changesets", tags=["changesets"])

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


@router.post("", response_model=ChangesetOut, status_code=201)
def stage(
    body: StageIn, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> ChangesetOut:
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
    engine: Engine = Depends(engine_dep),
) -> list[ChangesetOut]:
    rows = changes.list_changesets(engine, before_id=before_id, limit=limit)
    return [ChangesetOut(**r._mapping) for r in rows]


@router.get("/{cs_id}", response_model=ChangesetOut)
def get_changeset(cs_id: int, engine: Engine = Depends(engine_dep)) -> ChangesetOut:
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
    try:
        rows = changes.preview(engine, cs_id, after_id=after, limit=limit, statuses=status)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc
    return ItemPageOut(
        items=[r._mapping for r in rows],
        next_after=rows[-1].id if len(rows) == limit else None,
    )


@router.post("/{cs_id}/apply", response_model=RunOut)
def apply(
    cs_id: int, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> RunOut:
    try:
        return RunOut(**changes.apply(engine, cs_id, read_only=settings.read_only).__dict__)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc


@router.post("/{cs_id}/undo", response_model=RunOut)
def undo(
    cs_id: int, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> RunOut:
    try:
        return RunOut(**changes.undo(engine, cs_id, read_only=settings.read_only).__dict__)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc


@router.delete("/{cs_id}", status_code=204)
def discard(cs_id: int, engine: Engine = Depends(engine_dep)) -> None:
    try:
        changes.discard(engine, cs_id)
    except changes.ChangesetError as exc:
        raise _http(exc) from exc
