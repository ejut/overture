"""case-insensitive sort indexes on tracks

Backs `GET /api/tracks?sort=title|artist|album|album_artist`: with these, any page of a sorted
listing is an index range scan instead of a sort of the whole table. Plain CREATE INDEX (not
batch mode) so the FTS triggers on `tracks` survive.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = ("title", "artist", "album", "album_artist")


def upgrade() -> None:
    for col in _COLUMNS:
        op.create_index(f"ix_tracks_{col}_ci", "tracks", [sa.text(f"{col} COLLATE NOCASE"), "id"])


def downgrade() -> None:
    for col in _COLUMNS:
        op.drop_index(f"ix_tracks_{col}_ci", "tracks")
