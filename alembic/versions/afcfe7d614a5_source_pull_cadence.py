"""sources: the computed pull interval, the requests a pull makes, and the cap

The scheduler now computes each source's interval from what its pulls see
(api.pull_cadence): pull_interval_hours goes to ingest_target_hours after a
pull that saw a change and doubles after one that saw none, up to
ingest_ceiling_hours. pull_requests is the number of distinct requests the
last pull made, which the per-cycle request budget estimates from.

pull_cap_hours is the administrator's "pull at least every N hours", NULL for
no cap of the source's own. It takes over from ingest_interval_hours, which
stays as it is for the images still running during the roll: every reader in
them treats it as a number (a NULL would be due every cycle in the old
scheduler, and a TypeError in its failure back-off), so this revision does not
make it nullable or write it. The new images keep writing it, as the cap or 24
when there is none, until a later release stops reading and writing it and a
migration drops it.

On production on 2026-12-06, 9,318 sources held 24, the old default, which
becomes no cap; the 243 hourly and 8 four-hourly sources keep theirs as caps.

Additive: three nullable columns and a copy into one of them, about 250 rows.

Revision ID: afcfe7d614a5
Revises: 3c8e5b1d7a92
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "afcfe7d614a5"
down_revision: str | None = "3c8e5b1d7a92"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("pull_cap_hours", sa.Integer(), nullable=True))
    op.add_column("sources", sa.Column("pull_interval_hours", sa.Integer(), nullable=True))
    op.add_column("sources", sa.Column("pull_requests", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE sources SET pull_cap_hours = ingest_interval_hours "
        "WHERE ingest_interval_hours <> 24 AND pull_cap_hours IS NULL"
    )


def downgrade() -> None:
    op.drop_column("sources", "pull_requests")
    op.drop_column("sources", "pull_interval_hours")
    op.drop_column("sources", "pull_cap_hours")
