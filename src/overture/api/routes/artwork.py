from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from overture.api.deps import current_user, require_admin, session_dep
from overture.artwork import thumbs
from overture.artwork.store import MAX_BYTES, ArtworkError, get_store, normalize
from overture.db.tables import Track
from overture.tagio.base import TagError
from overture.tagio.registry import get_handler

router = APIRouter(tags=["artwork"], dependencies=[Depends(current_user)])

Size = Annotated[int | None, Query(description=f"thumbnail size: {thumbs.SIZES}")]


class UploadOut(BaseModel):
    sha: str
    mime: str
    width: int
    height: int
    size: int


def _image(
    sha: str, data: bytes, size: int | None, *, cache: str, etag_suffix: str = ""
) -> Response:
    mime = "image/jpeg"
    if size is not None:
        if size not in thumbs.SIZES:
            raise HTTPException(422, f"size must be one of {thumbs.SIZES}")
        try:
            data = thumbs.thumbnail(sha, data, size)
        except ArtworkError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        from overture.artwork.store import sniff_mime

        mime = sniff_mime(data)
    return Response(
        data,
        media_type=mime,
        headers={"ETag": f'"{sha}-{size or 0}{etag_suffix}"', "Cache-Control": cache},
    )


def _not_modified(request: Request, sha: str, size: int | None) -> bool:
    return f'"{sha}-{size or 0}"' in request.headers.get("if-none-match", "")


def _track_cover(session: Session, track_id: int) -> tuple[str, Path]:
    row = session.execute(select(Track.path, Track.tags).where(Track.id == track_id)).first()
    if row is None:
        raise HTTPException(404, f"track {track_id} does not exist")
    sha = row.tags.get("cover")
    if not sha:
        raise HTTPException(404, "this track has no embedded cover")
    return sha, Path(row.path)


def _serve_track_cover(request: Request, sha: str, path: Path, size: int | None) -> Response:
    headers = {"ETag": f'"{sha}-{size or 0}"', "Cache-Control": "private, max-age=3600"}
    if _not_modified(request, sha, size):
        return Response(status_code=304, headers=headers)
    store = get_store()
    data = store.get(sha)
    if data is None:  # not seen yet: pull it out of the file and remember it
        try:
            found = get_handler(path).read_cover(path)
        except (TagError, OSError) as exc:
            raise HTTPException(404, f"cannot read the file: {exc}") from exc
        if found is None:
            raise HTTPException(404, "the file no longer has a cover; rescan")
        sha = store.put(found[0])
        data = found[0]
    return _image(sha, data, size, cache="private, max-age=3600")


@router.get("/tracks/{track_id}/art")
def track_art(
    track_id: int, request: Request, size: Size = None, session: Session = Depends(session_dep)
) -> Response:
    """The embedded cover of one track (optionally as a thumbnail)."""
    sha, path = _track_cover(session, track_id)
    return _serve_track_cover(request, sha, path, size)


@router.get("/albums/art")
def album_art(
    album_key: str,
    request: Request,
    size: Size = None,
    session: Session = Depends(session_dep),
) -> Response:
    """A cover for an album: the one embedded in its lowest-numbered track that has one."""
    track_id = session.execute(
        select(func.min(Track.id)).where(
            Track.album_key == album_key, func.json_extract(Track.tags, "$.cover").is_not(None)
        )
    ).scalar()
    if track_id is None:
        raise HTTPException(404, "no cover for this album")
    sha, path = _track_cover(session, track_id)
    return _serve_track_cover(request, sha, path, size)


@router.get("/artwork/{sha}")
def artwork(sha: str, size: Size = None) -> Response:
    """An image from the artwork store by hash. Content-addressed, so cacheable forever."""
    data = get_store().get(sha)
    if data is None:
        raise HTTPException(404, "unknown image")
    return _image(sha, data, size, cache="private, max-age=31536000, immutable")


@router.post(
    "/artwork", response_model=UploadOut, status_code=201, dependencies=[Depends(require_admin)]
)
async def upload(
    request: Request,
    max_px: int | None = Query(None, ge=64, le=10000, description="shrink to fit this many pixels"),
    jpeg: bool = Query(False, description="re-encode as JPEG"),
) -> UploadOut:
    """Upload a JPEG or PNG (raw request body), optionally shrunk and/or converted to JPEG.

    Use the returned `sha` as a `cover` edit."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise HTTPException(413, "image too large")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "image too large")
    try:
        info = get_store().put_validated(normalize(bytes(body), max_px=max_px, jpeg=jpeg))
    except ArtworkError as exc:
        raise HTTPException(422, str(exc)) from exc
    return UploadOut(
        sha=info.sha, mime=info.mime, width=info.width, height=info.height, size=info.size
    )
