from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import Engine

from overture.api.deps import current_user, engine_dep
from overture.library.stats import library_stats

router = APIRouter(tags=["stats"], dependencies=[Depends(current_user)])


@router.get("/stats")
def stats(engine: Engine = Depends(engine_dep)) -> dict[str, Any]:
    """Library totals and breakdowns (cached for 30 seconds)."""
    return library_stats(engine)
