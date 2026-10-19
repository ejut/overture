"""Schema migrations (Alembic). Scripts live in `overture/db/migrations/versions`.

Add a migration after changing `db/tables.py`:

    alembic revision --autogenerate -m "what changed"

then review the generated script. Batch operations (autogenerate's default here) rebuild
the table and would drop the FTS triggers on `tracks`: use plain `op.add_column` /
`op.create_index` where SQLite allows it, or recreate the triggers in the same migration.

`upgrade` runs at startup and applies whatever the database has not seen yet.
"""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, Engine, inspect
from sqlalchemy.schema import SchemaItem

from overture.db.tables import Base

_FTS_PREFIX = "tracks_fts"


class MigrationError(RuntimeError):
    pass


def include_object(obj: SchemaItem, name: str | None, type_: str, *_: object) -> bool:
    """Hide what Alembic cannot model: the FTS5 table and its shadow tables, and the
    expression indexes (`*_ci`, COLLATE NOCASE) which it reflects as plain column indexes.
    Migrations manage those by hand."""
    if type_ == "table" and name is not None and name.startswith(_FTS_PREFIX):
        return False
    return not (type_ == "index" and name is not None and name.endswith("_ci"))


def alembic_config(connection: Connection | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _matches_models(conn: Connection) -> bool:
    ctx = MigrationContext.configure(conn, opts={"include_object": include_object})
    return not compare_metadata(ctx, Base.metadata)


def upgrade(engine: Engine, revision: str = "head") -> None:
    """Bring the database to `revision`, creating it on first run."""
    with engine.begin() as conn:
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables and "tracks" in tables:
            # Created by the old create_all() bootstrap, before migrations existed.
            if not _matches_models(conn):
                raise MigrationError(
                    "the database predates migrations and its schema is out of date; "
                    "delete it (the index is rebuilt by a scan) and restart"
                )
            command.stamp(alembic_config(conn), "head")
        command.upgrade(alembic_config(conn), revision)
