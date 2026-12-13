"""task_events: every step a task takes (api.task_history)

Additive: a new table and nothing else. It has no foreign key to tasks, so
creating it takes no lock on tasks or any other existing table, and a roll
cannot queue behind an open writer (core.migration_locks). An image older
than this one moves tasks without recording the step; its steps are simply
absent from the history while both run.

Revision ID: 9208d2501125
Revises: 5b1e7c9d2f40
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9208d2501125"
down_revision: str | None = "5b1e7c9d2f40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_events",
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("worker", sa.Text(), nullable=True),
        sa.Column("attempt", sa.BigInteger(), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("task_id", "id"),
    )


def downgrade() -> None:
    op.drop_table("task_events")
