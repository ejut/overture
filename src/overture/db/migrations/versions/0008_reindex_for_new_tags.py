"""re-read all tags once: composers, comment and the compilation flag are new

Same data migration as 0006: the scanner skips files whose mtime and size are unchanged, so zero
every stored mtime and the next scan re-reads each file exactly once (this also recomputes album
identity, which now treats a compilation without an album artist as "Various Artists").

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE tracks SET mtime_ns = 0")


def downgrade() -> None:
    pass  # the index is rebuildable; nothing to undo
