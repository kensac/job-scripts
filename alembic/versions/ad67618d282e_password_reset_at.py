"""When a password was last reset, so failed sign-ins before it stop counting

Additive: one nullable column on user_identities.

Revision ID: ad67618d282e
Revises: 833d32c567e1
Create Date: 2026-12-06 06:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ad67618d282e"
down_revision: Union[str, None] = "833d32c567e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_identities",
        sa.Column("password_reset_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_identities", "password_reset_at")
