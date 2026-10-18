from fastapi import APIRouter, Depends, HTTPException, Query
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
    sort: str = Query("path", description="path, title, artist, album, album_artist or track"),
    dir: str = Query("asc", pattern="^(asc|desc)$"),
    ids: str | None = Query(None, description="comma-separated track ids (max 500)"),
    session: Session = Depends(session_dep),
) -> queries.TrackPage:
    """Tracks, keyset-paginated; filter by album, artist, folder or ids, sort by path, title,
    artist, album, album artist or track."""
    try:
        return queries.list_tracks(
            session,
            cursor=cursor,
            limit=limit,
            album_key=album_key,
            artist_key=artist_key,
            folder=folder,
            ids=[int(i) for i in ids.split(",") if i.strip().isdigit()]
            if ids is not None
            else None,
            sort=sort,
            descending=dir == "desc",
        )
    except ValueError as exc:  # unknown sort, or a cursor from a different sort
        raise HTTPException(422, str(exc)) from exc


@router.get("/search", response_model=list[TrackOut])
def search(
    q: str,
    limit: int = Query(50, ge=1, le=queries.MAX_LIMIT),
    session: Session = Depends(session_dep),
) -> list[Track]:
    """Full-text search over title, artist, album and path (prefix and accent-insensitive), best
    match first."""
    try:
        return queries.search_tracks(session, q, limit=limit)
    except queries.SearchError as exc:
        raise HTTPException(422, str(exc)) from exc
