"""host_budget.pulls_open_at: when an address may next pull a rated host

A host can be given a request rate per address (host_requests_per_hour).
A pull of it then books the address's time for every request it makes
(api.hosts.take and settle), and the claim starts no pull of that host on
that address before pulls_open_at. Posting reads keep to next_allowed_at
alone, so a pull booked far ahead does not starve them.

Additive: a nullable column that starts empty, which every reader treats as
no booking. An older image neither reads nor writes it, so while both run
an older worker's pulls are spaced by the gap alone, as before.

Revision ID: 32088f03876a
Revises: 7fc7ed056bc5
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "32088f03876a"
down_revision: str | None = "7fc7ed056bc5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "host_budget", sa.Column("pulls_open_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("host_budget", "pulls_open_at")
