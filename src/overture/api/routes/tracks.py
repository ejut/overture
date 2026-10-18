from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from overture.api.deps import current_user, session_dep
from overture.api.schemas import TrackOut, TrackPageOut
from overture.db.tables import Track
from overture.library import queries

router = APIRouter(tags=["tracks"], dependencies=[Depends(current_user)])


@router.get("/tracks", response_model=TrackPageOut)
def list_tracks(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    album_key: str | None = None,
    artist_key: str | None = None,
    folder: str | None = None,
    ids: str | None = Query(None, description="comma-separated track ids (max 500)"),
    session: Session = Depends(session_dep),
) -> queries.TrackPage:
    return queries.list_tracks(
        session,
        cursor=cursor,
        limit=limit,
        album_key=album_key,
        artist_key=artist_key,
        folder=folder,
        ids=[int(i) for i in ids.split(",") if i.strip().isdigit()] if ids is not None else None,
    )


@router.get("/search", response_model=list[TrackOut])
def search(
    q: str,
    limit: int = Query(50, ge=1, le=queries.MAX_LIMIT),
    session: Session = Depends(session_dep),
) -> list[Track]:
    return queries.search_tracks(session, q, limit=limit)
