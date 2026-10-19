from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from overture.api.deps import current_user, engine_dep, require_admin, settings_dep
from overture.api.schemas import ChangesetOut
from overture.changes import engine as changes
from overture.config import Settings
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


@router.post(
    "/{name}", response_model=OpOut, status_code=201, dependencies=[Depends(require_admin)]
)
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
