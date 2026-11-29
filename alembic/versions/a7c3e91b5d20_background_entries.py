"""background_entries: a person's own write-ups of their work, for the drafts

A draft was written from the resume alone, and a resume holds a line per
project: 4.8 KB for the owner on 2026-11-29, so every answer reused the same
five bullets and a question about anything else came back empty. Each row is
one project, role or story in the person's own words, kept whole.

Additive: a new table nothing else reads yet.

Revision ID: a7c3e91b5d20
Revises: d3c1622e08a7
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e91b5d20"
down_revision: str | None = "d3c1622e08a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "background_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("period", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.UniqueConstraint("user_id", "title"),
        sa.CheckConstraint(
            "kind IN ('project', 'experience', 'story', 'other')", name="ck_background_entries_kind"
        ),
    )


def downgrade() -> None:
    op.drop_table("background_entries")
