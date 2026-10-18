from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Engine

from overture.api.deps import (
    current_user,
    engine_dep,
    musicbrainz_dep,
    require_admin,
    settings_dep,
)
from overture.api.schemas import ChangesetOut
from overture.changes import engine as changes
from overture.config import Settings
from overture.providers import enrich
from overture.providers.base import ProviderError
from overture.providers.musicbrainz import MusicBrainzClient

router = APIRouter(prefix="/enrich", tags=["enrich"], dependencies=[Depends(current_user)])


class CandidateOut(BaseModel):
    id: str
    title: str
    artists: list[str]
    date: str | None
    country: str | None
    track_count: int
    score: int
    matched: int
    total: int
    checked: bool
    fit: float


class StageIn(BaseModel):
    album_key: str
    release_id: str
    fields: list[str] = list(enrich.DEFAULT_FIELDS)


class StageOut(BaseModel):
    changeset: ChangesetOut
    matched: int
    unmatched: int


class EnrichStatus(BaseModel):
    configured: bool
    message: str | None
    fields: list[str]
    default_fields: list[str]


@router.get("/status", response_model=EnrichStatus)
def status(settings: Settings = Depends(settings_dep)) -> EnrichStatus:
    """Whether MusicBrainz lookups are configured, and which field groups can be taken."""
    try:
        enrich.require_identity(settings)
        message = None
    except enrich.EnrichError as exc:
        message = str(exc)
    return EnrichStatus(
        configured=message is None,
        message=message,
        fields=list(enrich.FIELD_GROUPS),
        default_fields=list(enrich.DEFAULT_FIELDS),
    )


@router.get("/candidates", response_model=list[CandidateOut])
def candidates(
    album_key: str,
    engine: Engine = Depends(engine_dep),
    client: MusicBrainzClient = Depends(musicbrainz_dep),
) -> list[CandidateOut]:
    """Releases that might be this album, best fit first. Contacts MusicBrainz (cached)."""
    try:
        found = enrich.find_candidates(engine, client, album_key)
    except enrich.EnrichError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return [
        CandidateOut(
            id=s.candidate.id,
            title=s.candidate.title,
            artists=s.candidate.artists,
            date=s.candidate.date,
            country=s.candidate.country,
            track_count=s.candidate.track_count,
            score=s.candidate.score,
            matched=s.matched,
            total=s.total,
            checked=s.checked,
            fit=round(s.fit, 3),
        )
        for s in found
    ]


@router.post(
    "/stage", response_model=StageOut, status_code=201, dependencies=[Depends(require_admin)]
)
def stage(
    body: StageIn,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
    client: MusicBrainzClient = Depends(musicbrainz_dep),
) -> StageOut:
    """Stage the chosen release's data for the album's matched tracks as a changeset."""
    try:
        staged = enrich.stage_match(
            engine, client, settings.library_roots, body.album_key, body.release_id, body.fields
        )
        summary = changes.summary(engine, staged.changeset_id)
    except changes.StageError as exc:
        raise HTTPException(422, [{"path": p, "error": e} for p, e in exc.errors]) from exc
    except enrich.EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return StageOut(
        changeset=ChangesetOut(**summary.__dict__),
        matched=staged.matched,
        unmatched=staged.unmatched,
    )
