"""payload_stores: each payload store the instance has used

Revision ID: a9c3e5f70b12
Revises: d4aacf84d28d
Create Date: 2026-12-05

A process records the store it opens (core.payloads.stores.claim), so one
on a directory another host cannot see is refused at start, and a store
whose objects were copied elsewhere names where they went. Empty until a
process on this release starts.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a9c3e5f70b12"
down_revision: str | None = "d4aacf84d28d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "payload_stores",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column(
            "first_used_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("moved_to", sa.Text(), nullable=True),
        sa.Column("moved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('s3', 'filesystem')", name="payload_stores_kind"),
        sa.CheckConstraint(
            "(moved_to IS NULL) = (moved_at IS NULL)", name="payload_stores_moved"
        ),
        sa.ForeignKeyConstraint(["moved_to"], ["payload_stores.name"]),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    op.drop_table("payload_stores")
