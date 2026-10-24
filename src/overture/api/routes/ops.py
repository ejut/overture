from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Engine, or_, select

from overture.api.deps import current_user, engine_dep, settings_dep
from overture.api.schemas import ChangesetOut
from overture.changes import engine as changes
from overture.config import Settings
from overture.db.tables import Track
from overture.ops import OpError
from overture.ops import stage as ops

router = APIRouter(prefix="/ops", tags=["ops"], dependencies=[Depends(current_user)])


class OpIn(BaseModel):
    ids: list[int] = Field(description="the tracks to operate on")
    params: dict[str, Any] = {}


class OpOut(BaseModel):
    changeset: ChangesetOut
    patches: int
    skipped: int
    skipped_examples: list[dict[str, str]]


@router.get("")
def operations() -> dict[str, str]:
    """Available operations and their titles."""
    return {name: title for name, (title, _) in ops.OPERATIONS.items()}


class ScopeOut(BaseModel):
    ids: list[int]
    total: int
    truncated: bool = Field(description=f"more tracks than the {ops.MAX_TRACKS} an operation takes")


@router.get("/scope", response_model=ScopeOut)
def scope(
    folder: str | None = Query(None, description="only this folder and everything below it"),
    engine: Engine = Depends(engine_dep),
) -> ScopeOut:
    """The ids of the tracks an operation should run on: a folder (with its subfolders) or, without
    `folder`, the whole library."""
    stmt = select(Track.id).order_by(Track.id)
    if folder:
        base = folder.rstrip("/")
        stmt = stmt.where(or_(Track.folder == base, Track.folder.like(base + "/%")))
    with engine.connect() as conn:
        ids = [i for (i,) in conn.execute(stmt)]
    return ScopeOut(ids=ids[: ops.MAX_TRACKS], total=len(ids), truncated=len(ids) > ops.MAX_TRACKS)


class PreviewExample(BaseModel):
    path: str
    changes: list[dict[str, Any]]
    rename_to: str | None


class PreviewOpOut(BaseModel):
    patches: int
    skipped: int
    skipped_examples: list[dict[str, str]]
    examples: list[PreviewExample]
    more: int


@router.post("/{name}/preview", response_model=PreviewOpOut)
def preview(
    name: str,
    body: OpIn,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> PreviewOpOut:
    """What a batch operation would change, track by track, without staging anything."""
    try:
        p = ops.preview_operation(engine, settings.library_roots, name, body.ids, body.params)
    except OpError as exc:
        raise HTTPException(422, str(exc)) from exc
    return PreviewOpOut(
        patches=p.patches,
        skipped=len(p.skipped),
        skipped_examples=[{"path": a, "reason": b} for a, b in p.skipped[:10]],
        examples=[PreviewExample(**e) for e in p.examples],
        more=p.more,
    )


@router.post("/{name}", response_model=OpOut, status_code=201)
def run(
    name: str,
    body: OpIn,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> OpOut:
    """Stage a batch operation on the given tracks as a changeset (nothing is written yet)."""
    try:
        staged = ops.stage_operation(engine, settings.library_roots, name, body.ids, body.params)
        summary = changes.summary(engine, staged.changeset_id)
    except OpError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ops.NothingToDoError as exc:
        raise HTTPException(409, str(exc)) from exc
    except changes.StageError as exc:
        raise HTTPException(422, [{"path": p, "error": e} for p, e in exc.errors]) from exc
    return OpOut(
        changeset=ChangesetOut(**summary.__dict__),
        patches=staged.patches,
        skipped=len(staged.skipped),
        skipped_examples=[{"path": p, "reason": r} for p, r in staged.skipped[:10]],
    )
