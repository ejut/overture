"""enrich suggestions

Confident MusicBrainz matches found by the bulk lookup job, awaiting review.

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-19 01:03:34.046608
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "enrich_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("album_key", sa.String(), nullable=False),
        sa.Column("album", sa.Text(), nullable=False),
        sa.Column("release_id", sa.String(), nullable=False),
        sa.Column("release_title", sa.Text(), nullable=False),
        sa.Column("release_artists", sa.JSON(), nullable=False),
        sa.Column("release_date", sa.String(), nullable=True),
        sa.Column("track_count", sa.Integer(), nullable=False),
        sa.Column("fit", sa.Double(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("album_key"),
    )


def downgrade() -> None:
    op.drop_table("enrich_suggestions")
