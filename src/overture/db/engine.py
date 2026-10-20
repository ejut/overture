from functools import lru_cache

from sqlalchemy import Engine, create_engine, event

from overture import runtime_settings
from overture.config import Settings, get_settings
from overture.db import migrate


def make_engine(settings: Settings) -> Engine:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # SQLite allows one writer at a time; wait (instead of failing) while another job commits,
    # for example the end of a large audit.
    engine = create_engine(f"sqlite:///{settings.db_path}", connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return engine


def init_db(engine: Engine) -> None:
    """Create the schema, or migrate an existing database to the latest version."""
    migrate.upgrade(engine)


@lru_cache
def get_engine() -> Engine:
    engine = make_engine(get_settings())
    init_db(engine)
    runtime_settings.load(engine)
    return engine
