"""Each worker reports the secrets it holds

A worker holds only the secrets its environment gives it (core.needs): a
host kept for its address need not hold the instance's model keys, the key
that decrypts what people stored, or the mail relay's password. Each worker
reports which it holds, so one without a secret leaves the kinds that need it
to a live worker with it (api.worker_lifecycle.capabilities). NULL is a
worker on an image older than this report, which held whatever it was given.
capabilities_release is the release that wrote it: an older image rewrites
release and leaves capabilities as the last newer image set it, so the report
holds only while the two agree, as browser_release does.

Revision ID: c3a8e1f05b27
Revises: 675cf37bcdc8
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c3a8e1f05b27"
down_revision: str | None = "675cf37bcdc8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable columns without a default: a catalog change, no rewrite.
    op.add_column(
        "worker_status",
        sa.Column("capabilities", postgresql.ARRAY(sa.Text()), nullable=True),
    )
    op.add_column(
        "worker_status", sa.Column("capabilities_release", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("worker_status", "capabilities_release")
    op.drop_column("worker_status", "capabilities")
