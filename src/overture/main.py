from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from overture.api.routes import health
from overture.config import get_settings
from overture.db.engine import make_engine
from overture.db.tables import Base


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Dev convenience; production schema changes go through Alembic (migrations/).
    Base.metadata.create_all(make_engine(get_settings()))
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Overture", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router, prefix="/api")
    return app


app = create_app()
