from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from overture.api.deps import current_user, session_dep
from overture.api.schemas import AlbumPageOut, ArtistPageOut
from overture.library import queries

router = APIRouter(tags=["library"], dependencies=[Depends(current_user)])


@router.get("/albums", response_model=AlbumPageOut)
def list_albums(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    artist_key: str | None = None,
    session: Session = Depends(session_dep),
) -> queries.AlbumPage:
    """Albums, grouped by album identity, with track counts and a cover flag (keyset-paginated by
    `cursor`)."""
    return queries.list_albums(session, cursor=cursor, limit=limit, artist_key=artist_key)


@router.get("/artists", response_model=ArtistPageOut)
def list_artists(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    session: Session = Depends(session_dep),
) -> queries.ArtistPage:
    """Main artists with album and track counts (keyset-paginated by `cursor`). Pass an
    `artist_key` to `/albums` to list one artist's albums."""
    return queries.list_artists(session, cursor=cursor, limit=limit)
