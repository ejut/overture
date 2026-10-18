from functools import lru_cache

from sqlalchemy import Engine, create_engine, event

from overture.config import Settings, get_settings
from overture.db.fts import FTS_DDL
from overture.db.tables import Base


def make_engine(settings: Settings) -> Engine:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{settings.db_path}")

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return engine


def init_db(engine: Engine) -> None:
    """Create tables and FTS objects if missing. Dev convenience; schema changes
    will move to Alembic migrations."""
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for ddl in FTS_DDL:
            conn.exec_driver_sql(ddl)


@lru_cache
def get_engine() -> Engine:
    engine = make_engine(get_settings())
    init_db(engine)
    return engine
