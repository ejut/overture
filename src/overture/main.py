from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from overture.api.routes import changesets, health, integrations, jobs, library, tracks
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.integrations.navidrome import RescanNotifier
from overture.jobs.tasks import HANDLERS
from overture.jobs.workers import Worker
from overture.library.watcher import start_watching


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    notifier = RescanNotifier(get_settings)
    app.state.navidrome = notifier
    worker = Worker(  # get_engine() also creates the database
        get_engine(), get_settings, HANDLERS, on_files_changed=notifier.request
    )
    worker.start()
    watcher = start_watching(get_engine(), get_settings())
    try:
        yield
    finally:
        if watcher:
            watcher.stop()
        worker.stop()
        notifier.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Overture", version="0.1.0", lifespan=lifespan)
    for router in (
        health.router,
        tracks.router,
        library.router,
        changesets.router,
        jobs.router,
        integrations.router,
    ):
        app.include_router(router, prefix="/api")
    web = get_settings().web_dir
    if (web / "index.html").is_file():  # mounted last so it never shadows /api
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


app = create_app()
