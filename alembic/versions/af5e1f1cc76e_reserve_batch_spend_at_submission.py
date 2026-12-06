"""Reserve a batch's projected spend at submission

A batch counted toward the weekly spend cap and its payer's token budget only
once its results were collected, which can be 24 hours (48 on Gemini) after
the provider accepted and began billing it. Every submission in between passed
the pre-check against spend that excluded the batches still running. Each
batch now records what it was projected to cost when it was submitted; every
check counts the ledger plus the reservations still open
(api.budget.reservations), and collection replaces a reservation with the
ledger rows in one transaction.

Additive and nullable: an older image neither reads nor writes these columns,
and a batch it submits holds no reservation, as before. ai_batches held 563
rows (tests/production_profile.json), and the partial index starts empty.

Revision ID: af5e1f1cc76e
Revises: 5e7d2c9a41b3
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "af5e1f1cc76e"
down_revision: str | None = "5e7d2c9a41b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OPEN = "settled_at IS NULL AND reserved_until IS NOT NULL"


def upgrade() -> None:
    op.add_column("ai_batches", sa.Column("reserved_usd", sa.Numeric(), nullable=True))
    op.add_column("ai_batches", sa.Column("reserved_tokens", sa.BigInteger(), nullable=True))
    op.add_column(
        "ai_batches",
        sa.Column("reserved_until", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        "ai_batches", sa.Column("settled_at", postgresql.TIMESTAMP(timezone=True), nullable=True)
    )
    op.create_index(
        "idx_ai_batches_open_reservations",
        "ai_batches",
        ["payer_id"],
        unique=False,
        postgresql_where=sa.text(_OPEN),
    )


def downgrade() -> None:
    op.drop_index("idx_ai_batches_open_reservations", table_name="ai_batches")
    op.drop_column("ai_batches", "settled_at")
    op.drop_column("ai_batches", "reserved_until")
    op.drop_column("ai_batches", "reserved_tokens")
    op.drop_column("ai_batches", "reserved_usd")
