from collections.abc import Iterator

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy import ColumnElement, Engine
from sqlalchemy.orm import Session

from overture.config import Settings, get_settings
from overture.db.engine import get_engine
from overture.library import filters
from overture.providers.coverart import CoverArtClient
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
    """The signed-in user, or 401. With authentication disabled everyone is a local admin."""
    if not settings.auth_enabled:
        return auth.LOCAL_ADMIN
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


def require_admin(user: auth.AuthUser = Depends(current_user)) -> auth.AuthUser:
    if not user.is_admin:
        raise HTTPException(403, "administrator access required")
    return user


def musicbrainz_dep(
    engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)
) -> Iterator[MusicBrainzClient]:
    """A MusicBrainz client with the shared response cache (overridden in tests)."""
    from datetime import timedelta

    from overture.providers.cache import ResponseCache
    from overture.providers.enrich import EnrichError, require_identity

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


def coverart_dep(settings: Settings = Depends(settings_dep)) -> Iterator[CoverArtClient]:
    """A Cover Art Archive client (overridden in tests)."""
    from overture.providers.enrich import EnrichError, require_identity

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
