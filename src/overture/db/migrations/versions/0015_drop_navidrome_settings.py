"""forget saved Navidrome settings (integration removed; the password was kept in clear text)

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEYS = ("navidrome_url", "navidrome_user", "navidrome_password", "rescan_debounce_seconds")


def upgrade() -> None:
    placeholders = ", ".join(f"'{k}'" for k in KEYS)
    op.execute(f"DELETE FROM app_settings WHERE key IN ({placeholders})")


def downgrade() -> None:
    pass  # the values are gone on purpose
