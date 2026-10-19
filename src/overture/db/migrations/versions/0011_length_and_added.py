"""track length and the date a file was added

`length_s` is read from the audio when a file is indexed, `added_ns` is the file's creation
time (modification time where the filesystem has no creation time). Existing rows get
`added_ns` from their stored mtime, and every stored mtime is zeroed so the next scan re-reads
each file once to fill in `length_s`.

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tracks", sa.Column("length_s", sa.Double(), nullable=True))
    op.add_column("tracks", sa.Column("added_ns", sa.Integer(), nullable=True))
    op.execute("UPDATE tracks SET added_ns = mtime_ns")
    op.execute("UPDATE tracks SET mtime_ns = 0")


def downgrade() -> None:
    # Plain DROP COLUMN: a batch rebuild of the table would drop the FTS triggers.
    op.drop_column("tracks", "added_ns")
    op.drop_column("tracks", "length_s")
