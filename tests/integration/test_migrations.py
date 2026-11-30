from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from overture.config import Settings
from overture.db import migrate
from overture.db.engine import init_db, make_engine
from overture.db.tables import Base


def fresh(tmp_path: Path) -> Engine:
    return make_engine(Settings(data_dir=tmp_path / "data"))


def test_models_match_migrations(tmp_path: Path) -> None:
    """Fails when tables.py changed without a migration."""
    engine = fresh(tmp_path)
    init_db(engine)
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": migrate.include_object})
        assert compare_metadata(ctx, Base.metadata) == []


def test_upgrade_is_idempotent_and_versioned(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    init_db(engine)
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0015"
        assert "tracks_fts" in inspect(conn).get_table_names()


def test_fts_triggers_work_after_migration(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tracks (path, mtime_ns, size, tags, title, artist, album, "
                "album_artist, artist_key, album_key, folder) "
                "VALUES ('/m/a.flac', 1, 1, '{}', 'Crème brûlée', '', '', '', '', '', '/m')"
            )
        )
        hits = conn.execute(text("SELECT rowid FROM tracks_fts WHERE tracks_fts MATCH 'creme'"))
        assert len(hits.all()) == 1


def test_downgrade_removes_everything(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    init_db(engine)
    with engine.begin() as conn:
        from alembic import command

        command.downgrade(migrate.alembic_config(conn), "base")
    with engine.connect() as conn:
        assert set(inspect(conn).get_table_names()) == {"alembic_version"}


def test_upgrade_keeps_existing_data(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    migrate.upgrade(engine, "0001")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tracks (path, mtime_ns, size, tags, title, artist, album, "
                "album_artist, artist_key, album_key, folder) "
                "VALUES ('/m/a.flac', 1, 2, '{}', 'Crème brûlée', '', '', '', '', '', '/m')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO changesets (label, status, created_at, updated_at) "
                "VALUES ('x', 'applied', '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO changeset_items (changeset_id, path, patch, before, status) "
                "VALUES (1, '/m/a.flac', '{}', '{}', 'applied')"
            )
        )
    migrate.upgrade(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT path, size, device, inode FROM tracks")).one()
        assert tuple(row) == ("/m/a.flac", 2, None, None)
        assert conn.execute(text("SELECT count(*) FROM changeset_items")).scalar() == 1
        hits = conn.execute(text("SELECT rowid FROM tracks_fts WHERE tracks_fts MATCH 'creme'"))
        assert len(hits.all()) == 1


def test_adopts_database_created_before_migrations(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    init_db(engine)
    with engine.begin() as conn:  # simulate the old create_all() bootstrap
        conn.execute(text("DROP TABLE alembic_version"))
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0015"


def test_outdated_unversioned_database_is_refused(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tracks (id INTEGER PRIMARY KEY, path TEXT)"))
    with pytest.raises(migrate.MigrationError, match="delete it"):
        init_db(engine)


def test_saved_navidrome_settings_are_forgotten(tmp_path: Path) -> None:
    engine = fresh(tmp_path)
    migrate.upgrade(engine, "0014")
    with engine.begin() as conn:
        for key, value in [("navidrome_password", '"s3cret"'), ("discogs_token", '"keep"')]:
            conn.execute(
                text("INSERT INTO app_settings (key, value) VALUES (:k, :v)"),
                {"k": key, "v": value},
            )
    migrate.upgrade(engine)
    with engine.connect() as conn:
        keys = conn.execute(text("SELECT key FROM app_settings")).scalars().all()
    assert keys == ["discogs_token"]
