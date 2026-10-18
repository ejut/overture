"""baseline schema

Tables as of the first migrated release, plus the FTS5 index over `tracks` and the triggers
that keep it in sync. The FTS statements are frozen copies: change them in a new migration.

Revision ID: 0001
Revises:
Create Date: 2026-10-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "changesets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.create_index("ix_jobs_status", ["status", "id"], unique=False)

    op.create_table(
        "tracks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("mtime_ns", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("artist", sa.Text(), nullable=False),
        sa.Column("album", sa.Text(), nullable=False),
        sa.Column("album_artist", sa.Text(), nullable=False),
        sa.Column("track_number", sa.Integer(), nullable=True),
        sa.Column("disc_number", sa.Integer(), nullable=True),
        sa.Column("artist_key", sa.String(), nullable=False),
        sa.Column("album_key", sa.String(), nullable=False),
        sa.Column("folder", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("path"),
    )
    with op.batch_alter_table("tracks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_tracks_album_key"), ["album_key"], unique=False)
        batch_op.create_index(batch_op.f("ix_tracks_artist_key"), ["artist_key"], unique=False)
        batch_op.create_index(batch_op.f("ix_tracks_folder"), ["folder"], unique=False)

    op.create_table(
        "changeset_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("changeset_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("patch", sa.JSON(), nullable=False),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["changeset_id"], ["changesets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("changeset_items", schema=None) as batch_op:
        batch_op.create_index("ix_items_changeset", ["changeset_id", "id"], unique=False)

    op.execute(
        """CREATE VIRTUAL TABLE tracks_fts USING fts5(
        title, artist, album, album_artist, path,
        content='tracks', content_rowid='id', tokenize='unicode61 remove_diacritics 2')"""
    )
    op.execute(
        """CREATE TRIGGER tracks_ai AFTER INSERT ON tracks BEGIN
        INSERT INTO tracks_fts(rowid, title, artist, album, album_artist, path)
        VALUES (new.id, new.title, new.artist, new.album, new.album_artist, new.path); END"""
    )
    op.execute(
        """CREATE TRIGGER tracks_ad AFTER DELETE ON tracks BEGIN
        INSERT INTO tracks_fts(tracks_fts, rowid, title, artist, album, album_artist, path)
        VALUES ('delete', old.id, old.title, old.artist, old.album, old.album_artist, old.path);
        END"""
    )
    op.execute(
        """CREATE TRIGGER tracks_au AFTER UPDATE ON tracks BEGIN
        INSERT INTO tracks_fts(tracks_fts, rowid, title, artist, album, album_artist, path)
        VALUES ('delete', old.id, old.title, old.artist, old.album, old.album_artist, old.path);
        INSERT INTO tracks_fts(rowid, title, artist, album, album_artist, path)
        VALUES (new.id, new.title, new.artist, new.album, new.album_artist, new.path); END"""
    )


def downgrade() -> None:
    for trigger in ("tracks_au", "tracks_ad", "tracks_ai"):
        op.execute(f"DROP TRIGGER {trigger}")
    op.execute("DROP TABLE tracks_fts")
    with op.batch_alter_table("changeset_items", schema=None) as batch_op:
        batch_op.drop_index("ix_items_changeset")

    op.drop_table("changeset_items")
    with op.batch_alter_table("tracks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tracks_folder"))
        batch_op.drop_index(batch_op.f("ix_tracks_artist_key"))
        batch_op.drop_index(batch_op.f("ix_tracks_album_key"))

    op.drop_table("tracks")
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_index("ix_jobs_status")

    op.drop_table("jobs")
    op.drop_table("changesets")
