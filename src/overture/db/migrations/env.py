"""Alembic environment. At runtime the app passes its connection in via
`config.attributes["connection"]`; the `alembic` CLI falls back to the configured database."""

from alembic import context
from sqlalchemy import Connection

from overture.config import get_settings
from overture.db.engine import make_engine
from overture.db.migrate import include_object
from overture.db.tables import Base


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_object=include_object,
        render_as_batch=True,  # SQLite cannot ALTER most things in place
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    engine = make_engine(get_settings())
    with engine.connect() as conn:
        _run(conn)
    engine.dispose()


run()
