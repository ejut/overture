"""re-read all tags once: album identity no longer uses the MusicBrainz release id

`tracks.album_key` is computed when a file is indexed, and until now began with `mb:<release id>`
for tracks that carried one. Zero every stored mtime so the next scan re-derives it for each
file exactly once (a data migration; the schema does not change).

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE tracks SET mtime_ns = 0")


def downgrade() -> None:
    pass  # the index is rebuildable; nothing to undo
