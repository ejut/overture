from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import ColumnElement
from sqlalchemy.orm import Session

from overture.api.deps import current_user, session_dep, track_filters
from overture.api.schemas import TrackPageOut
from overture.db.tables import Track
from overture.library import queries
from overture.tagio import registry
from overture.tagio.base import TagError

router = APIRouter(tags=["tracks"], dependencies=[Depends(current_user)])


@router.get("/tracks", response_model=TrackPageOut)
def list_tracks(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    album_key: str | None = None,
    artist_key: str | None = None,
    folder: str | None = None,
    recursive: bool = Query(False, description="with `folder`: include its subfolders"),
    sort: str = Query("path", description="path, title, artist, album, album_artist or track"),
    dir: str = Query("asc", pattern="^(asc|desc)$"),
    ids: str | None = Query(None, description="comma-separated track ids (max 500)"),
    where: list[ColumnElement[bool]] = Depends(track_filters),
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
            recursive=recursive,
            ids=[int(i) for i in ids.split(",") if i.strip().isdigit()]
            if ids is not None
            else None,
            sort=sort,
            descending=dir == "desc",
            where=where,
        )
    except ValueError as exc:  # unknown sort, or a cursor from a different sort
        raise HTTPException(422, str(exc)) from exc


@router.get("/search", response_model=TrackPageOut)
def search(
    q: str,
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    where: list[ColumnElement[bool]] = Depends(track_filters),
    session: Session = Depends(session_dep),
) -> queries.TrackPage:
    """Search with qualifiers (artist:, year:1990..1999, genre:, has:cover, ...), keyset-paginated.

    Plain words are prefix-matched over title, artist, album and path, best match first.
    """
    try:
        return queries.search_page(session, q, cursor=cursor, limit=limit, where=where)
    except ValueError as exc:  # a misused filter, or a cursor from another query
        raise HTTPException(422, str(exc)) from exc


@router.get("/tracks/{track_id}/info")
def track_info(track_id: int, session: Session = Depends(session_dep)) -> dict[str, Any]:
    """Facts read from the file itself: codec, bitrate, sample rate, channels, bit depth, tag
    formats and size. Nothing here is indexed; it is read when asked for."""
    path = session.get(Track, track_id)
    if path is None:
        raise HTTPException(404, "no such track")
    try:
        return registry.audio_info(Path(path.path))
    except FileNotFoundError as exc:
        raise HTTPException(404, "the file is gone") from exc
    except (TagError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
