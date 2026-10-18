from fastapi import APIRouter, Depends

from overture.api.deps import settings_dep
from overture.config import Settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health(settings: Settings = Depends(settings_dep)) -> dict[str, object]:
    """Liveness check (also reports read-only mode)."""
    return {"status": "ok", "read_only": settings.read_only}
