from collections.abc import Iterator

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy import ColumnElement, Engine
from sqlalchemy.orm import Session

from overture.config import Settings, get_settings
from overture.db.engine import get_engine
from overture.demo.providers import DemoCoverArt, DemoCoverFinder, DemoMusicBrainz
from overture.library import filters
from overture.providers.acoustid import AcoustIdClient, fpcalc_path
from overture.providers.base import ReleaseSource
from overture.providers.coverart import CoverArtClient
from overture.providers.covers import CoverFinder
from overture.providers.discogs import DiscogsClient
from overture.providers.musicbrainz import MusicBrainzClient
from overture.security import auth

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = "x-overture-client"


def settings_dep() -> Settings:
    return get_settings()


def engine_dep() -> Engine:
    return get_engine()


def session_dep() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


def current_user(
    request: Request,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> auth.AuthUser:
    """The signed-in user, or 401. With authentication disabled nobody has to sign in."""
    if not settings.auth_enabled:
        return auth.LOCAL_USER
    token = request.cookies.get(auth.COOKIE)
    user = auth.user_for_token(engine, token, settings.session_days) if token else None
    if user is None:
        raise HTTPException(401, "not authenticated")
    # Cookies ride along on cross-site requests; a custom header cannot, without a CORS
    # preflight that we never grant. SameSite=Lax on the cookie is the first line of defence.
    if request.method not in SAFE_METHODS and CSRF_HEADER not in request.headers:
        raise HTTPException(403, f"missing {CSRF_HEADER} header")
    return user


def require_client_header(request: Request) -> None:
    """For public POST routes (login, setup, logout): the same cross-site protection as
    authenticated writes, so another website cannot sign a visitor in or out."""
    if CSRF_HEADER not in request.headers:
        raise HTTPException(403, f"missing {CSRF_HEADER} header")


def musicbrainz_dep(
    engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> Iterator[MusicBrainzClient]:
    """A MusicBrainz client with the shared response cache (overridden in tests)."""
    from datetime import timedelta

    from overture.providers.cache import ResponseCache
    from overture.providers.enrich import EnrichError, require_identity

    if settings.demo:
        yield DemoMusicBrainz()  # type: ignore[misc]
        return
    try:
        require_identity(settings)
    except EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    client = MusicBrainzClient(
        settings.musicbrainz_user_agent,
        base_url=settings.musicbrainz_base_url,
        cache=ResponseCache(engine, timedelta(days=settings.musicbrainz_cache_days)),
    )
    try:
        yield client
    finally:
        client.close()


def discogs_dep(
    engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> Iterator[DiscogsClient]:
    """A Discogs client with the shared response cache (overridden in tests)."""
    from datetime import timedelta

    from overture.providers.cache import ResponseCache

    if not settings.discogs_token:
        raise HTTPException(
            409, "Discogs is not set up: add a personal access token under Settings → Discogs"
        )
    client = DiscogsClient(
        settings.musicbrainz_user_agent,
        settings.discogs_token,
        cache=ResponseCache(engine, timedelta(days=settings.musicbrainz_cache_days)),
    )
    try:
        yield client
    finally:
        client.close()


def acoustid_dep(settings: Settings = Depends(settings_dep)) -> Iterator[AcoustIdClient]:
    """An AcoustID client (overridden in tests)."""
    if not settings.acoustid_api_key:
        raise HTTPException(
            409, "AcoustID is not set up: add an application key under Settings → AcoustID"
        )
    if fpcalc_path() is None:
        raise HTTPException(
            409,
            "fpcalc (Chromaprint) is not installed on the server, so songs cannot be "
            "fingerprinted. Install libchromaprint-tools or chromaprint.",
        )
    client = AcoustIdClient(settings.acoustid_api_key, settings.musicbrainz_user_agent)
    try:
        yield client
    finally:
        client.close()


def cover_finder_dep(settings: Settings = Depends(settings_dep)) -> Iterator[CoverFinder]:
    """The extra cover art sources that are switched on (overridden in tests)."""
    if settings.demo:
        yield DemoCoverFinder()  # type: ignore[misc]
        return
    finder = CoverFinder(
        settings.musicbrainz_user_agent,
        itunes=settings.cover_itunes,
        deezer=settings.cover_deezer,
        fanart_key=settings.fanart_api_key,
    )
    try:
        yield finder
    finally:
        finder.close()


def release_source_dep(
    request: Request,
    source: str = Query(
        "musicbrainz", pattern="^(musicbrainz|discogs)$", description="where releases come from"
    ),
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> Iterator[ReleaseSource]:
    """The client for the requested release source. Test overrides of `musicbrainz_dep` and
    `discogs_dep` are honoured, since this calls them directly."""
    dep = discogs_dep if source == "discogs" else musicbrainz_dep
    override = request.app.dependency_overrides.get(dep)
    if override is not None:
        yield override()
        return
    yield from dep(engine, settings)


def coverart_dep(settings: Settings = Depends(settings_dep)) -> Iterator[CoverArtClient]:
    """A Cover Art Archive client (overridden in tests)."""
    from overture.providers.enrich import EnrichError, require_identity

    if settings.demo:
        yield DemoCoverArt()  # type: ignore[misc]
        return

    try:
        require_identity(settings)
    except EnrichError as exc:
        raise HTTPException(409, str(exc)) from exc
    client = CoverArtClient(settings.musicbrainz_user_agent)
    try:
        yield client
    finally:
        client.close()


def track_filters(
    missing: str | None = Query(None, description="comma-separated fields a track lacks"),
    audit: str | None = Query(None, description="comma-separated audit checks with open findings"),
    find: str | None = Query(
        None, description="text to find (the search syntax), narrows the list"
    ),
) -> list[ColumnElement[bool]]:
    """The `missing`, `audit` and `find` parameters of the browsing lists as SQL conditions."""
    try:
        return filters.conditions(missing, audit, find)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
