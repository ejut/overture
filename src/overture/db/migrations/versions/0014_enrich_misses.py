"""why albums found no confident MusicBrainz match

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "enrich_misses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("album_key", sa.String(), nullable=False, unique=True),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("candidates", sa.Integer(), nullable=False),
        sa.Column("best_release_id", sa.String(), nullable=True),
        sa.Column("best_title", sa.Text(), nullable=True),
        sa.Column("best_artists", sa.JSON(), nullable=False),
        sa.Column("best_fit", sa.Double(), nullable=True),
        sa.Column("matched", sa.Integer(), nullable=True),
        sa.Column("total", sa.Integer(), nullable=True),
        sa.Column("release_tracks", sa.Integer(), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("enrich_misses")
