"""Store which postings a person's For you ranks

user_settings.for_you_scope: 'software_data_ml' (core.tech_scope) or NULL,
which ranks nothing. Before this column every person's For you ranked the
software, data and ML scope, so the column is added with that value as its
default, which every existing row takes without being rewritten, and the
default is then dropped, so a row made from now on starts with no scope and
the person (or a search preset they pick) chooses one.

Revision ID: 3c8e5a1f7d42
Revises: a9c3e5f70b12
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c8e5a1f7d42"
down_revision: str | None = "a9c3e5f70b12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A constant default is stored in the catalog, so the add rewrites no
    # row; dropping it afterwards leaves the existing rows their value.
    op.add_column(
        "user_settings",
        sa.Column("for_you_scope", sa.Text(), server_default="software_data_ml", nullable=True),
    )
    op.alter_column("user_settings", "for_you_scope", server_default=None)
    op.create_check_constraint(
        "ck_user_settings_for_you_scope",
        "user_settings",
        "for_you_scope IN ('software_data_ml')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_user_settings_for_you_scope", "user_settings", type_="check")
    op.drop_column("user_settings", "for_you_scope")
