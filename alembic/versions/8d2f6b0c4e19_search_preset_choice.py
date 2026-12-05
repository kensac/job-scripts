"""Keep a person's answer to which search preset they start from

user_settings.search_preset (a core.search_presets key, or 'none') and when
they gave it. NULL is never asked, which onboarding tells apart from a
person who chose none. Additive and nullable: no row changes.

Revision ID: 8d2f6b0c4e19
Revises: 3c8e5a1f7d42
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d2f6b0c4e19"
down_revision: str | None = "3c8e5a1f7d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user_settings", sa.Column("search_preset", sa.Text(), nullable=True))
    op.add_column(
        "user_settings",
        sa.Column("search_preset_chosen_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_settings", "search_preset_chosen_at")
    op.drop_column("user_settings", "search_preset")
