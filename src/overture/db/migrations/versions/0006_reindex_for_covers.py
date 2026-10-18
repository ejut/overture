"""re-read all tags once: the index now records the cover hash

`tags.cover` is new. Rows indexed earlier do not have it, and the scanner skips files whose
mtime and size are unchanged, so zero every stored mtime: the next scan re-reads each file
exactly once (a data migration; the schema itself does not change).

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE tracks SET mtime_ns = 0")


def downgrade() -> None:
    pass  # the index is rebuildable; nothing to undo
