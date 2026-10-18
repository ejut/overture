"""track file identity and item path index

Adds device/inode to tracks (move detection; NULL until the next scan backfills them)
and an index on changeset item paths (remapping items when files move).

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-18 23:46:48.699503
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ALTER/CREATE INDEX on purpose, not batch mode: a batch operation rebuilds the
    # table, which would drop the FTS sync triggers attached to `tracks`.
    op.add_column("tracks", sa.Column("device", sa.Integer(), nullable=True))
    op.add_column("tracks", sa.Column("inode", sa.Integer(), nullable=True))
    op.create_index("ix_tracks_inode", "tracks", ["device", "inode"])
    op.create_index("ix_items_path", "changeset_items", ["path"])


def downgrade() -> None:
    op.drop_index("ix_items_path", "changeset_items")
    op.drop_index("ix_tracks_inode", "tracks")
    op.drop_column("tracks", "inode")
    op.drop_column("tracks", "device")
