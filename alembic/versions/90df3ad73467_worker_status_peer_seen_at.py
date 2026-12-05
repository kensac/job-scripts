"""worker_status.peer_seen_at: when a worker last ran beside another

Revision ID: 90df3ad73467
Revises: b7e2c4a91f30
Create Date: 2026-12-05 14:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "90df3ad73467"
down_revision: Union[str, None] = "b7e2c4a91f30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable with no default: a catalog-only change on a table of a few rows.
    op.add_column(
        "worker_status",
        sa.Column("peer_seen_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("worker_status", "peer_seen_at")
