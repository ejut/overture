from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from overture.api.routes import changesets, health, library, tracks
from overture.db.engine import get_engine


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    get_engine()  # creates the database and schema on first start
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Overture", version="0.1.0", lifespan=lifespan)
    for router in (health.router, tracks.router, library.router, changesets.router):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
