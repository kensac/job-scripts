"""Each worker reports whether it runs the browser fetch tier

A host sets JOBTRACKER_BROWSER_FETCH=0 when it has no memory for a headless
Chrome, and its page fetches stop at the cheaper tiers. The flag lives in that
host's environment, so the API learns it only from the worker's own report,
and reads it to say whether a board whose postings only the browser reads is
read at all. NULL is a worker on an image older than this report, which always
ran the browser.

Revision ID: b7e2c4a91f30
Revises: d4aacf84d28d
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7e2c4a91f30"
down_revision: str | None = "d4aacf84d28d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A nullable column without a default: a catalog change, no rewrite.
    op.add_column("worker_status", sa.Column("browser", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("worker_status", "browser")
