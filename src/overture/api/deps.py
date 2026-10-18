from collections.abc import Iterator

from sqlalchemy.orm import Session

from overture.config import Settings, get_settings
from overture.db.engine import make_engine

_engine = None


def settings_dep() -> Settings:
    return get_settings()


def session_dep() -> Iterator[Session]:
    global _engine
    if _engine is None:
        _engine = make_engine(get_settings())
    with Session(_engine) as session:
        yield session
