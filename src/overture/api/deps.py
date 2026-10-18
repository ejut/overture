from collections.abc import Iterator

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from overture.config import Settings, get_settings
from overture.db.engine import get_engine


def settings_dep() -> Settings:
    return get_settings()


def session_dep() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


def engine_dep() -> Engine:
    return get_engine()
