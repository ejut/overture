import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from overture.api.deps import (
    acoustid_dep,
    cover_finder_dep,
    coverart_dep,
    current_user,
    engine_dep,
    musicbrainz_dep,
    release_source_dep,
    session_dep,
    settings_dep,
)
from overture.api.schemas import ChangesetOut, JobOut
from overture.artwork.store import ArtworkError, get_store, inspect, normalize
from overture.changes import engine as changes
from overture.config import Settings
from overture.db.repositories import suggestions as suggestions_repo
from overture.db.tables import Track
from overture.jobs import queue
from overture.providers import bulk, enrich
from overture.providers.acoustid import AcoustIdClient, fingerprint, fpcalc_path
from overture.providers.base import ProviderError, ReleaseSource, ReleaseTrack
from overture.providers.coverart import CoverArtClient
from overture.providers.covers import CoverFinder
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
    cover_sha: str | None = None  # a cover from POST /enrich/cover, put on every track


class StageOut(BaseModel):
    changeset: ChangesetOut
    matched: int
    unmatched: int
    covers: int = 0  # albums that got a cover (bulk accept with covers)


class SourcesOut(BaseModel):
    discogs: bool = Field(description="a Discogs token is saved")
    acoustid: bool = Field(description="an AcoustID key is saved and fpcalc is installed")
    acoustid_note: str | None = Field(description="what is missing for AcoustID, if anything")
    cover_sources: list[str] = Field(description="extra places the cover picker looks")


class EnrichStatus(BaseModel):
    configured: bool
    message: str | None
    fields: list[str]
    default_fields: list[str]
    sources: SourcesOut


@router.get("/status", response_model=EnrichStatus)
def status(settings: Settings = Depends(settings_dep)) -> EnrichStatus:
    """Whether MusicBrainz lookups are configured, and which field groups can be taken."""
    try:
        enrich.require_identity(settings)
        message = None
    except enrich.EnrichError as exc:
        message = str(exc)
    acoustid_note = None
    if not settings.acoustid_api_key:
        acoustid_note = "no application key saved"
    elif fpcalc_path() is None:
        acoustid_note = "fpcalc (Chromaprint) is not installed on the server"
    covers = []
    if settings.cover_itunes:
        covers.append("Apple Music")
    if settings.cover_deezer:
        covers.append("Deezer")
    if settings.fanart_api_key:
        covers.append("Fanart.tv")
    return EnrichStatus(
        configured=message is None,
        message=message,
        fields=list(enrich.FIELD_GROUPS),
        default_fields=list(enrich.DEFAULT_FIELDS),
        sources=SourcesOut(
            discogs=bool(settings.discogs_token),
            acoustid=acoustid_note is None,
            acoustid_note=acoustid_note,
            cover_sources=covers,
        ),
    )


class SearchGuess(BaseModel):
    artist: str
    album: str
    year: str


@router.get("/guess", response_model=SearchGuess)
def guess(
    album_key: str,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> SearchGuess:
    """The artist and album Overture would search for, from tags and folder names."""
    try:
        artist, album, year = enrich.guess_for_album(engine, album_key, settings.library_roots)
    except enrich.EnrichError as exc:
        raise HTTPException(404, str(exc)) from exc
    return SearchGuess(artist=artist, album=album, year=year)


@router.get("/candidates", response_model=list[CandidateOut])
def candidates(
    album_key: str,
    artist: str | None = Query(None, max_length=200, description="override the searched artist"),
    album: str | None = Query(None, max_length=200, description="override the searched album"),
    year: str | None = Query(None, max_length=4, description="prefer releases from this year"),
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
    client: ReleaseSource = Depends(release_source_dep),
) -> list[CandidateOut]:
    """Releases that might be this album, best fit first. Contacts MusicBrainz (cached).

    `artist` and `album` replace the terms guessed from tags and folder names."""
    try:
        found = enrich.find_candidates(
            engine,
            client,
            album_key,
            artist=artist,
            album=album,
            year=year,
            roots=settings.library_roots,
        )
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
            fit=round(min(s.fit, 1.0), 3),  # the year bonus can push it past 1
        )
        for s in found
    ]


@router.post("/stage", response_model=StageOut, status_code=201)
def stage(
    body: StageIn,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
    client: ReleaseSource = Depends(release_source_dep),
) -> StageOut:
    """Stage the chosen release's data for the album's matched tracks as a changeset."""
    try:
        staged = enrich.stage_match(
            engine,
            client,
            settings.library_roots,
            body.album_key,
            body.release_id,
            body.fields,
            body.cover_sha,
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


class CoverOut(BaseModel):
    sha: str
    width: int
    height: int
    size: int


_MBID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


@router.post("/cover", response_model=CoverOut)
def fetch_cover(
    release_id: str,
    max_px: int = Query(1000, ge=64, le=3000),
    client: CoverArtClient = Depends(coverart_dep),
) -> CoverOut:
    """Download a release's front cover from the Cover Art Archive into the artwork store (shrunk
    to `max_px` and stored as JPEG). Use the returned `sha` as a `cover` edit or `cover_sha`."""
    if not _MBID.match(release_id):
        raise HTTPException(422, "release_id must be a MusicBrainz release id")
    try:
        data = client.front(release_id, size=1200 if max_px > 500 else 500)
        info = get_store().put_validated(normalize(data, max_px=max_px, jpeg=True))
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    except ArtworkError as exc:
        raise HTTPException(422, str(exc)) from exc
    return CoverOut(sha=info.sha, width=info.width, height=info.height, size=info.size)


class CoverChoice(BaseModel):
    source: str
    label: str
    sha: str
    width: int
    height: int


@router.get("/covers", response_model=list[CoverChoice])
def find_covers(
    album: str = Query(..., max_length=200, description="the album's title"),
    artist: str = Query("", max_length=200),
    release_id: str | None = Query(
        None, description="a MusicBrainz release: adds its archive cover"
    ),
    mb: MusicBrainzClient = Depends(musicbrainz_dep),
    caa: CoverArtClient = Depends(coverart_dep),
    finder: CoverFinder = Depends(cover_finder_dep),
) -> list[CoverChoice]:
    """Front covers for an album from every source that is switched on (the Cover Art Archive
    for a MusicBrainz release, Apple Music, Deezer, Fanart.tv), downloaded into the artwork
    store. Use a `sha` as a `cover` edit or `cover_sha`. Sources that fail are skipped."""
    if release_id is not None and not _MBID.match(release_id):
        raise HTTPException(422, "release_id must be a MusicBrainz release id")
    jobs: list[tuple[str, str, Callable[[], bytes]]] = []
    group_id = None
    if release_id:
        jobs.append(
            (
                "Cover Art Archive",
                "front cover of the release",
                partial(caa.front, release_id, size=500),
            )
        )
        if "Fanart.tv" in finder.sources("x"):
            try:
                group_id = mb.get_release(release_id).group_id
            except ProviderError:
                group_id = None
    for c in finder.find(artist, album, release_group_id=group_id):
        jobs.append((c.source, c.label, partial(finder.fetch, c.url)))

    def download(job: tuple[str, str, Callable[[], bytes]]) -> bytes | None:
        try:
            return normalize(job[2](), max_px=1000, jpeg=True)
        except (ProviderError, ArtworkError):
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        images = list(pool.map(download, jobs))
    out: dict[str, CoverChoice] = {}
    for (source, label, _), data in zip(jobs, images, strict=True):
        if data is None:
            continue
        info = get_store().put_validated(data)
        out.setdefault(
            info.sha,
            CoverChoice(
                source=source, label=label, sha=info.sha, width=info.width, height=info.height
            ),
        )
    return list(out.values())


class IdentifyIn(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=40)


class IdentifyRelease(BaseModel):
    id: str
    title: str
    date: str | None
    country: str | None


class IdentifyMatch(BaseModel):
    score: float
    recording_id: str
    title: str
    artists: list[str]
    releases: list[IdentifyRelease]


class IdentifyTrack(BaseModel):
    track_id: int
    path: str
    title: str
    error: str | None
    matches: list[IdentifyMatch]


@router.post("/identify", response_model=list[IdentifyTrack])
def identify(
    body: IdentifyIn,
    engine: Engine = Depends(engine_dep),
    client: AcoustIdClient = Depends(acoustid_dep),
) -> list[IdentifyTrack]:
    """Identify songs by fingerprint with AcoustID. Each track gets its best matches (recording,
    artists and the releases it appears on), or an error such as an unreadable file. Slow:
    about a second a song. Nothing is changed; stage the result with the usual changeset calls."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(Track.id, Track.path, Track.title).where(Track.id.in_(body.track_ids))
        ).all()
    by_id = {r.id: r for r in rows}
    out: list[IdentifyTrack] = []
    for track_id in body.track_ids:
        row = by_id.get(track_id)
        if row is None:
            continue
        error = None
        matches: list[IdentifyMatch] = []
        try:
            duration, fp = fingerprint(Path(row.path))
            for m in client.lookup(duration, fp)[:3]:
                matches.append(
                    IdentifyMatch(
                        score=round(m.score, 3),
                        recording_id=m.recording_id,
                        title=m.title,
                        artists=m.artists,
                        releases=[
                            IdentifyRelease(id=r.id, title=r.title, date=r.date, country=r.country)
                            for r in m.releases
                        ],
                    )
                )
            if not matches:
                error = "AcoustID does not know this recording"
        except ProviderError as exc:
            if "key" in str(exc) or "rate limiting" in str(exc) or "unreachable" in str(exc):
                raise HTTPException(502, str(exc)) from exc  # no point trying the others
            error = str(exc)
        out.append(
            IdentifyTrack(
                track_id=row.id, path=row.path, title=row.title, error=error, matches=matches
            )
        )
    return out


@router.get("/release-art")
def release_art(
    release_id: str,
    size: int = Query(250, ge=250, le=500),
    client: CoverArtClient = Depends(coverart_dep),
) -> Response:
    """A release's front cover from the Cover Art Archive, passed through for the Matches page
    (the browser never talks to the archive itself). 404 when there is none."""
    if not _MBID.match(release_id):
        raise HTTPException(422, "release_id must be a MusicBrainz release id")
    try:
        data = client.front(release_id, size=500 if size > 250 else 250)
        mime = inspect(data).mime
    except (ProviderError, ArtworkError) as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})


class PreviewChangeOut(BaseModel):
    field: str
    old: object
    new: object


class PreviewRemoteOut(BaseModel):
    disc: int
    number: int
    title: str


class PreviewTrackOut(BaseModel):
    id: int
    path: str
    title: str
    remote: PreviewRemoteOut | None
    changes: list[PreviewChangeOut]


class PreviewOut(BaseModel):
    release_title: str
    release_artists: list[str]
    release_date: str | None
    source: str = "musicbrainz"
    label: str | None = None  # record label and catalogue number, where the source has them
    catalog_number: str | None = None
    genres: list[str] = []
    tracks: list[PreviewTrackOut]
    unmatched_remote: list[PreviewRemoteOut]


def _remote(r: ReleaseTrack) -> PreviewRemoteOut:
    return PreviewRemoteOut(disc=r.disc, number=r.number, title=r.title)


@router.get("/preview", response_model=PreviewOut)
def preview(
    album_key: str,
    release_id: str,
    fields: list[str] = Query(list(enrich.DEFAULT_FIELDS)),
    cover_sha: str | None = None,
    engine: Engine = Depends(engine_dep),
    client: ReleaseSource = Depends(release_source_dep),
) -> PreviewOut:
    """Per local track, what taking `fields` from the release would change (nothing is staged)."""
    try:
        # the page sends them comma-separated; repeated parameters work too
        wanted = [f for item in fields for f in item.split(",") if f]
        p = enrich.preview_match(engine, client, album_key, release_id, wanted, cover_sha)
    except enrich.EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return PreviewOut(
        release_title=p.release.title,
        release_artists=p.release.artists,
        release_date=p.release.date,
        source=p.release.source,
        label=p.release.label,
        catalog_number=p.release.catalog_number,
        genres=p.release.genres,
        tracks=[
            PreviewTrackOut(
                id=t.id,
                path=t.path,
                title=t.title,
                remote=_remote(t.remote) if t.remote else None,
                changes=[PreviewChangeOut(field=f, old=o, new=n) for f, o, n in t.changes],
            )
            for t in p.tracks
        ],
        unmatched_remote=[_remote(r) for r in p.unmatched_remote],
    )


class SuggestionOut(BaseModel):
    id: int
    album_key: str
    album: str
    release_id: str
    release_title: str
    release_artists: list[str]
    release_date: str | None
    track_count: int
    fit: float


class SuggestionPage(BaseModel):
    items: list[SuggestionOut]
    next_after: int | None
    counts: dict[str, int]


class UnmatchedOut(BaseModel):
    album_key: str
    album: str
    album_artist: str
    folder: str
    track_count: int
    reason: str = Field(description="untitled, too_few, not_looked_up, not_found or unclear")
    detail: str
    candidates: int = 0
    best_release_id: str | None = None
    best_title: str | None = None
    best_artists: list[str] = []
    best_fit: float | None = None
    matched: int | None = None
    total: int | None = None
    release_tracks: int | None = None
    checked_at: str | None = None


class UnmatchedPage(BaseModel):
    items: list[UnmatchedOut]
    next_after: str | None
    total: int


class AcceptIn(BaseModel):
    ids: list[int]
    fields: list[str] = list(enrich.BULK_FIELDS)
    cover: bool = False  # also download each release's front cover and put it on the album


@router.post("/suggest", response_model=JobOut, status_code=202)
def suggest(
    retry: bool = Query(
        False, description="also look again at albums an earlier lookup gave up on"
    ),
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> JobOut:
    """Start a background lookup of confident MusicBrainz matches for albums without a release id.

    Only albums that still need one are searched: not those with ids, a suggestion, or a lookup
    that already found nothing (unless `retry`).

    Slow (about a second per request, a few requests per album) and resumable; nothing is written
    to your files: matches become suggestions to accept or reject."""
    try:
        enrich.require_identity(settings)
    except enrich.EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    job, _ = queue.enqueue(engine, "suggest_matches", {"retry": True} if retry else None)
    return JobOut(**job)


class LibraryState(BaseModel):
    albums: int
    matched: int = Field(description="albums whose tracks all have a release id")
    partial: int = Field(description="albums with a release id on some tracks only")
    completable: int = Field(description="of those, albums where the rest can be filled in")
    tracks_without_id: int
    suggested_open: int
    suggested_accepted: int
    suggested_rejected: int
    tried_not_found: int
    tried_unclear: int
    too_few: int
    untitled: int
    to_look_up: int = Field(description="albums the next lookup will search for")


@router.get("/state", response_model=LibraryState)
def library_state(engine: Engine = Depends(engine_dep)) -> LibraryState:
    """How much of the library is tied to MusicBrainz releases, album by album, and what is left to
    do about the rest."""
    with engine.connect() as conn:
        state = suggestions_repo.library_state(conn, bulk.MIN_TRACKS)
    state.pop("completable_albums")
    return LibraryState(**state)


class CompleteOut(BaseModel):
    changeset: ChangesetOut
    albums: int
    tracks: int


@router.post("/complete", response_model=CompleteOut, status_code=201)
def complete_ids(
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
    client: MusicBrainzClient = Depends(musicbrainz_dep),
) -> CompleteOut:
    """For albums where some tracks have a release id and the rest do not, stage the missing ids
    (no search: the release is already known). One changeset for all of them."""
    with engine.connect() as conn:
        state = suggestions_repo.library_state(conn, bulk.MIN_TRACKS)
    pairs = [(a["album_key"], a["release_id"]) for a in state["completable_albums"]]
    if not pairs:
        raise HTTPException(409, "no album has a release id on only some of its tracks")
    try:
        staged = enrich.stage_matches(engine, client, settings.library_roots, pairs, ["ids"])
        summary = changes.summary(engine, staged.changeset_id)
    except enrich.EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return CompleteOut(
        changeset=ChangesetOut(**summary.__dict__), albums=len(pairs), tracks=staged.matched
    )


@router.get("/suggestions", response_model=SuggestionPage)
def suggestions(
    status: str = Query("open", pattern="^(open|rejected|accepted)$"),
    after: int = 0,
    limit: int = Query(100, ge=1, le=500),
    engine: Engine = Depends(engine_dep),
) -> SuggestionPage:
    """Suggested matches, keyset-paginated by `after` (the id of the last row seen)."""
    with engine.connect() as conn:
        rows = suggestions_repo.list_page(conn, status=status, after_id=after, limit=limit)
        counts = suggestions_repo.counts(conn)
    return SuggestionPage(
        items=[
            SuggestionOut(**{k: r._mapping[k] for k in SuggestionOut.model_fields}) for r in rows
        ],
        next_after=rows[-1].id if len(rows) == limit else None,
        counts=counts,
    )


def _unmatched_item(r: dict[str, Any]) -> UnmatchedOut:
    miss = r["miss"]
    base = {k: r[k] for k in ("album_key", "album", "album_artist", "folder", "track_count")}
    if miss is not None:
        return UnmatchedOut(
            **base,
            reason=miss.reason,
            detail=miss.detail,
            candidates=miss.candidates,
            best_release_id=miss.best_release_id,
            best_title=miss.best_title,
            best_artists=miss.best_artists or [],
            best_fit=miss.best_fit,
            matched=miss.matched,
            total=miss.total,
            release_tracks=miss.release_tracks,
            checked_at=miss.checked_at.isoformat() if miss.checked_at else None,
        )
    if r["album_key"].startswith("folder:"):
        reason, detail = (
            "untitled",
            "These tracks have no album tag, so there is nothing to look up. Name the album "
            "first, or match it by hand.",
        )
    elif r["track_count"] < bulk.MIN_TRACKS:
        n = r["track_count"]
        reason, detail = (
            "too_few",
            f"Only {n} track{'s' if n != 1 else ''}: the automatic lookup skips albums under "
            f"{bulk.MIN_TRACKS} tracks because singles and short EPs are too ambiguous. "
            "Match it by hand.",
        )
    else:
        reason, detail = "not_looked_up", "Not looked up yet: press Find matches."
    return UnmatchedOut(**base, reason=reason, detail=detail)


@router.get("/unmatched", response_model=UnmatchedPage)
def unmatched(
    after: str = "",
    limit: int = Query(100, ge=1, le=500),
    engine: Engine = Depends(engine_dep),
) -> UnmatchedPage:
    """Albums with no MusicBrainz release id and no suggestion, each with the reason the lookup
    gave up (or why it never tried), the closest release it saw, and how well that fit."""
    with engine.connect() as conn:
        rows = suggestions_repo.unmatched_albums(conn)
    page = [r for r in rows if r["album_key"] > after][:limit]
    more = len(page) == limit and page[-1]["album_key"] != rows[-1]["album_key"]
    return UnmatchedPage(
        items=[_unmatched_item(r) for r in page],
        next_after=page[-1]["album_key"] if more else None,
        total=len(rows),
    )


@router.post("/suggestions/reject", status_code=204)
def reject(body: AcceptIn, engine: Engine = Depends(engine_dep)) -> None:
    """Mark suggestions as rejected; they are not offered again."""
    with engine.begin() as conn:
        suggestions_repo.set_status(conn, body.ids, "rejected")


@router.post(
    "/suggestions/accept",
    response_model=StageOut,
    status_code=201,
)
def accept(
    body: AcceptIn,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
    client: MusicBrainzClient = Depends(musicbrainz_dep),
    art: CoverArtClient = Depends(coverart_dep),
) -> StageOut:
    """Stage the chosen suggestions as ONE changeset (ids by default); mark them accepted.

    With `cover`, each release's front cover is fetched from the Cover Art Archive (one request
    per album, so it takes a while); albums whose release has none are staged without one."""
    with engine.connect() as conn:
        rows = suggestions_repo.get_many(conn, body.ids)
    if not rows:
        raise HTTPException(404, "none of those suggestions is open")
    covers: dict[str, str] = {}
    if body.cover:
        for r in rows:
            try:
                data = art.front(r.release_id, size=1200)
                covers[r.album_key] = (
                    get_store().put_validated(normalize(data, max_px=1000, jpeg=True)).sha
                )
            except (ProviderError, ArtworkError):
                continue  # this release has no usable cover: the rest of its data still goes in
    try:
        staged = enrich.stage_matches(
            engine,
            client,
            settings.library_roots,
            [(r.album_key, r.release_id) for r in rows],
            body.fields,
            covers,
        )
        summary = changes.summary(engine, staged.changeset_id)
    except changes.StageError as exc:
        raise HTTPException(422, [{"path": p, "error": e} for p, e in exc.errors]) from exc
    except enrich.EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    with engine.begin() as conn:
        suggestions_repo.set_status(conn, [r.id for r in rows], "accepted")
    return StageOut(
        changeset=ChangesetOut(**summary.__dict__),
        matched=staged.matched,
        unmatched=staged.unmatched,
        covers=len(covers),
    )


class ArtistInfoOut(BaseModel):
    found: bool
    name: str
    id: str | None = None
    type: str | None = None
    country: str | None = None
    area: str | None = None
    begin: str | None = None
    end: str | None = None
    ended: bool = False
    disambiguation: str = ""
    genres: list[str] = []
    links: dict[str, str] = {}


@router.get("/artist", response_model=ArtistInfoOut)
def artist_info(
    artist_key: str,
    session: Session = Depends(session_dep),
    client: MusicBrainzClient = Depends(musicbrainz_dep),
) -> ArtistInfoOut:
    """What MusicBrainz knows about one of the library's artists (type, country, active years,
    genres, links to Wikipedia and others). Matched by exact name; `found` is false when
    MusicBrainz has no artist with that name. Contacts MusicBrainz (cached)."""
    name = session.execute(
        select(func.min(Track.album_artist)).where(Track.artist_key == artist_key)
    ).scalar_one()
    if not name:
        raise HTTPException(404, "no such artist")
    try:
        info = client.find_artist(name)
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    if info is None:
        return ArtistInfoOut(found=False, name=name)
    return ArtistInfoOut(found=True, **{**info.__dict__, "name": info.name or name})
