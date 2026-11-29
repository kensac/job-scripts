"""apply_accounts: applicant accounts the extension keeps per hiring site

Workday tenants, iCIMS and Oracle careers sites ask for an account before the
application. The extension signs up and signs in for the person with an
address from their profile and a password generated per site, stored only
encrypted with the application key.

Revision ID: a7c3e91d5b20
Revises: d3c1622e08a7
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c3e91d5b20"
down_revision: str | None = "d3c1622e08a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "apply_accounts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("ats", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_enc", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("signed_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signed_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "host"),
    )


def downgrade() -> None:
    op.drop_table("apply_accounts")
