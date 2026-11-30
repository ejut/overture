import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from overture import demo
from overture.api.routes import (
    artwork,
    audit,
    auth,
    changesets,
    duplicates,
    enrich,
    health,
    jobs,
    library,
    ops,
    settings,
    stats,
    system,
    tracks,
    users,
)
from overture.changes.backup import BackupStore
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.jobs.tasks import HANDLERS
from overture.jobs.workers import Worker
from overture.library.watcher import start_watching
from overture.security import auth as security_auth
from overture.security.throttle import LoginThrottle

log = logging.getLogger("overture.auth")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "frame-ancestors 'none'"
    ),
}


def _prepare_auth(app: FastAPI) -> None:
    """Create the configured admin, or print a one-time setup code for the first-run page."""
    settings = get_settings()
    app.state.setup_code = None
    if not settings.auth_enabled:
        log.warning("authentication is DISABLED: anyone who can reach this port can edit files")
        return
    engine = get_engine()
    if security_auth.bootstrap_user(engine, settings):
        log.warning("created user %r from OVERTURE_ADMIN_USER", settings.admin_user)
    if not security_auth.has_users(engine):
        app.state.setup_code = security_auth.make_setup_code()
        log.warning(
            "no users yet. Open the web UI and create your account with setup code: %s "
            "(or run `overture user add NAME`)",
            app.state.setup_code,
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.demo:
        demo.prepare(settings)  # before the database is opened: it starts empty
    _prepare_auth(app)  # get_engine() also creates the database
    backups = BackupStore.from_settings(get_settings())
    if backups:
        backups.prune()
    worker = Worker(get_engine(), get_settings, HANDLERS)
    worker.start()
    resetter = None
    if settings.demo:
        demo.start(get_engine())
        resetter = demo.Resetter(get_engine(), settings, settings.demo_reset_minutes)
        resetter.start()
    watcher = None if settings.demo else start_watching(get_engine(), get_settings())
    try:
        yield
    finally:
        if resetter:
            resetter.stop()
        if watcher:
            watcher.stop()
        worker.stop()


def configure_logging(level: str) -> None:
    """Send Overture's own log records (jobs, auth, watcher) to stderr next to uvicorn's."""
    logger = logging.getLogger("overture")
    logger.setLevel(level.upper() if level.upper() in logging.getLevelNamesMapping() else "INFO")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.propagate = False


def create_app() -> FastAPI:
    configure_logging(get_settings().log_level)
    app = FastAPI(title="Overture", version="0.1.0", lifespan=lifespan)
    app.state.login_throttle = LoginThrottle()
    app.state.client_throttle = LoginThrottle(max_failures=30)

    @app.middleware("http")
    async def demo_guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if get_settings().demo and demo.blocked(request.method, request.url.path):
            return JSONResponse({"detail": "Not available in the demo"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            # Personal data: never let a shared proxy cache it (artwork sets its own policy).
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            # The UI's files: always ask whether they changed (a cheap 304 when not), so a new
            # version shows up on the next load, not whenever the browser decides to look.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(OverflowError)
    async def number_out_of_range(request: Request, exc: OverflowError) -> JSONResponse:
        # e.g. a track id of 10**20 in the URL: not a server fault, and SQLite cannot store it
        return JSONResponse({"detail": "number out of range"}, status_code=422)

    @app.exception_handler(UnicodeDecodeError)
    async def body_not_utf8(request: Request, exc: UnicodeDecodeError) -> JSONResponse:
        return JSONResponse({"detail": "request body is not valid UTF-8"}, status_code=400)

    for router in (
        health.router,
        auth.router,
        users.router,
        audit.router,
        artwork.router,
        duplicates.router,
        enrich.router,
        ops.router,
        settings.router,
        stats.router,
        system.router,
        tracks.router,
        library.router,
        changesets.router,
        jobs.router,
    ):
        app.include_router(router, prefix="/api")
    web = get_settings().web_dir
    if (web / "index.html").is_file():  # mounted last so it never shadows /api
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


app = create_app()
