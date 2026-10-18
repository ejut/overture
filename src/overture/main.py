from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from overture.api.routes import changesets, health, jobs, library, tracks
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.jobs.tasks import HANDLERS
from overture.jobs.workers import Worker


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    worker = Worker(get_engine(), get_settings, HANDLERS)  # also creates the database
    worker.start()
    try:
        yield
    finally:
        worker.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Overture", version="0.1.0", lifespan=lifespan)
    for router in (health.router, tracks.router, library.router, changesets.router, jobs.router):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
