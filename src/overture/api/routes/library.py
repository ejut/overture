from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Engine
from sqlalchemy.orm import Session

from overture.api.deps import current_user, engine_dep, session_dep, settings_dep, track_filters
from overture.api.schemas import AlbumPageOut, ArtistPageOut
from overture.audit.runner import check_infos
from overture.config import Settings
from overture.db.repositories import audit as audit_repo
from overture.library import filters, queries
from overture.library.album import album_detail
from overture.library.suggest import suggest as suggest_library
from overture.library.values import used_values

router = APIRouter(tags=["library"], dependencies=[Depends(current_user)])


@router.get("/albums", response_model=AlbumPageOut)
def list_albums(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    artist_key: str | None = None,
    where: list[ColumnElement[bool]] = Depends(track_filters),
    session: Session = Depends(session_dep),
) -> queries.AlbumPage:
    """Albums, grouped by album identity, with track counts and a cover flag (keyset-paginated by
    `cursor`)."""
    return queries.list_albums(
        session, cursor=cursor, limit=limit, artist_key=artist_key, where=where
    )


@router.get("/artists", response_model=ArtistPageOut)
def list_artists(
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=queries.MAX_LIMIT),
    where: list[ColumnElement[bool]] = Depends(track_filters),
    session: Session = Depends(session_dep),
) -> queries.ArtistPage:
    """Main artists with album and track counts (keyset-paginated by `cursor`). Pass an
    `artist_key` to `/albums` to list one artist's albums."""
    return queries.list_artists(session, cursor=cursor, limit=limit, where=where)


class SuggestOut(BaseModel):
    artists: list[dict[str, object]]
    albums: list[dict[str, object]]
    songs: list[dict[str, object]]


@router.get("/suggest", response_model=SuggestOut)
def suggest(q: str = "", session: Session = Depends(session_dep)) -> SuggestOut:
    """Typeahead: artists, albums and songs fuzzily matching `q` (tolerates typos and unfinished
    words), best first. Each album/artist/song carries what a link to it needs."""
    return SuggestOut(**suggest_library(session, q))


class ValueOut(BaseModel):
    value: str
    tracks: int


@router.get("/values", response_model=list[ValueOut])
def values(
    field: str,
    q: str = "",
    limit: int = Query(10, ge=1, le=50),
    session: Session = Depends(session_dep),
) -> list[ValueOut]:
    """Values already used for a tag (artists, album, album_artists, genres, composers, comment)
    that contain `q`: the edit panel's drop-down suggestions."""
    try:
        return [ValueOut(**v) for v in used_values(session, field, q, limit)]  # type: ignore[arg-type]
    except ValueError as err:
        raise HTTPException(422, str(err)) from err


class FilterChoice(BaseModel):
    id: str
    label: str
    open: int | None = None  # audit checks: open findings


class FilterChoices(BaseModel):
    missing: list[FilterChoice]
    audit: list[FilterChoice]


@router.get("/filters", response_model=FilterChoices)
def filter_choices(engine: Engine = Depends(engine_dep)) -> FilterChoices:
    """What the list filters (`missing=`, `audit=` on /tracks, /albums, /artists) accept: the
    tags a track can lack, and the audit checks with how many findings each has open."""
    with engine.connect() as conn:
        open_by_check: dict[str, int] = {}
        for check, _severity, n in audit_repo.counts(conn):
            open_by_check[check] = open_by_check.get(check, 0) + n
    return FilterChoices(
        missing=[FilterChoice(id=i, label=label) for i, label in filters.MISSING_LABELS.items()],
        audit=[
            FilterChoice(id=c.name, label=c.title, open=open_by_check.get(c.name, 0))
            for c in check_infos()
            if not c.name.startswith("missing_")  # covered, live, by `missing`
        ],
    )


class FolderOut(BaseModel):
    path: str
    tracks: int  # tracks directly in this folder


class FoldersOut(BaseModel):
    roots: list[str]
    folders: list[FolderOut]


@router.get("/roots", response_model=list[str])
def list_roots(settings: Settings = Depends(settings_dep)) -> list[str]:
    """The configured library folders (the UI hides them at the start of displayed paths)."""
    return [str(r) for r in settings.library_roots]


@router.get("/folders", response_model=FoldersOut)
def list_folders(
    where: list[ColumnElement[bool]] = Depends(track_filters),
    session: Session = Depends(session_dep),
    settings: Settings = Depends(settings_dep),
) -> FoldersOut:
    """The library roots and every folder that holds tracks, for the directory browser. List a
    folder's tracks with `/tracks?folder=…&recursive=true`."""
    folders = sorted(queries.folder_counts(session, where))
    return FoldersOut(
        roots=[str(r) for r in settings.library_roots],
        folders=[FolderOut(path=p, tracks=n) for p, n in folders],
    )


class AlbumSuggestionOut(BaseModel):
    release_id: str
    release_title: str
    release_artists: list[str]
    release_date: str | None
    fit: float
    status: str


class AlbumFindingOut(BaseModel):
    id: int
    check: str
    severity: str
    message: str
    fixable: bool


class AlbumDetailOut(BaseModel):
    album_key: str
    album: str
    album_artist: str
    artist_key: str
    track_count: int
    disc_count: int
    total_length_s: float
    tracks_without_length: int
    total_size: int
    years: list[str]
    genres: list[str]
    formats: dict[str, int]
    folders: list[str]
    cover: str | None
    release_ids: list[str]
    tracks_without_release_id: int
    suggestion: AlbumSuggestionOut | None
    findings: list[AlbumFindingOut]


@router.get("/album", response_model=AlbumDetailOut)
def get_album(
    album_key: str,
    session: Session = Depends(session_dep),
    engine: Engine = Depends(engine_dep),
) -> AlbumDetailOut:
    """One album: totals, years, genres, formats, folders, cover, its MusicBrainz release ids, a
    pending match suggestion and the open audit findings about its tracks. List its tracks with
    `/tracks?album_key=`."""
    detail = album_detail(session, album_key)
    if detail is None:
        raise HTTPException(404, "no such album")
    with engine.connect() as conn:
        findings = audit_repo.for_tracks(conn, detail.track_ids)
    suggestion = detail.suggestion
    return AlbumDetailOut(
        **{k: v for k, v in vars(detail).items() if k not in ("track_ids", "suggestion")},
        suggestion=AlbumSuggestionOut.model_validate(suggestion, from_attributes=True)
        if suggestion
        else None,
        findings=[
            AlbumFindingOut(
                id=f.id,
                check=f.check_name,
                severity=f.severity,
                message=f.message,
                fixable=bool(f.fix),
            )
            for f in findings
        ],
    )
