from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from overture.api.deps import current_user, require_admin, settings_dep
from overture.config import Settings
from overture.integrations.navidrome import NavidromeClient, NavidromeError, RescanNotifier

router = APIRouter(
    prefix="/integrations/navidrome", tags=["integrations"], dependencies=[Depends(current_user)]
)


class RescanOut(BaseModel):
    at: datetime
    ok: bool
    message: str


class NavidromeStatus(BaseModel):
    configured: bool
    rescan_pending: bool
    last_rescan: RescanOut | None


def _notifier(request: Request) -> RescanNotifier:
    return request.app.state.navidrome  # type: ignore[no-any-return]


@router.get("", response_model=NavidromeStatus)
def status(request: Request, settings: Settings = Depends(settings_dep)) -> NavidromeStatus:
    """Whether Navidrome is configured, a pending rescan, and the last rescan result."""
    notifier = _notifier(request)
    last = notifier.last
    return NavidromeStatus(
        configured=NavidromeClient.from_settings(settings) is not None,
        rescan_pending=notifier.pending(),
        last_rescan=RescanOut(**last.__dict__) if last else None,
    )


@router.post("/test", dependencies=[Depends(require_admin)])
def test_connection(settings: Settings = Depends(settings_dep)) -> dict[str, bool]:
    """Check the URL and credentials with a Subsonic `ping`."""
    client = NavidromeClient.from_settings(settings)
    if client is None:
        raise HTTPException(409, "Navidrome is not configured")
    try:
        client.ping()
    except NavidromeError as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        client.close()
    return {"ok": True}


@router.post("/rescan", dependencies=[Depends(require_admin)], response_model=RescanOut)
def rescan(request: Request, settings: Settings = Depends(settings_dep)) -> RescanOut:
    """Ask Navidrome to rescan right now, skipping the debounce."""
    if NavidromeClient.from_settings(settings) is None:
        raise HTTPException(409, "Navidrome is not configured")
    outcome = _notifier(request).rescan_now()
    if not outcome.ok:
        raise HTTPException(502, outcome.message)
    return RescanOut(**outcome.__dict__)
