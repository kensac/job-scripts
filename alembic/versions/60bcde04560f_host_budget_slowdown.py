"""host_budget.slowdown and slowed_at: a refusal's slowing eases with the clock

A refusal right after the host answered used to double pace_seconds, and
each success took a tenth off it. A success comes one gap after the last,
so a gap of hours took about a day to come back (one address's Workday gap
was 11,769 s on 2026-12-09). The slowdown is now a factor the refusal
doubles and the clock halves every api.hosts.RECOVERY_HALF_LIFE seconds
after slowed_at; pace_seconds is the gap it gives, kept for the admin views.

Existing rows carry the slowing they had, as at most api.hosts.SLOWEST of
the 30 s first-refusal gap, so they ease back to the configured pace within
the hour without a hand edit. A gap the old pace set past what the carried
slowdown allows is shortened to it, and pace_seconds with it, so a worker
on the older image during the roll books no gap of hours from the old
value; a refusal's hold (held_until) is kept.

Additive: two columns with defaults, and an update of rows already slowed.
An older image ignores the new columns and goes on doubling pace_seconds
until it is replaced.

Revision ID: 60bcde04560f
Revises: c3a7e91d5b20
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "60bcde04560f"
down_revision: str | None = "c3a7e91d5b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# api.hosts.REFUSED_MIN_SECONDS and SLOWEST as of this revision.
FIRST_GAP = 30.0
SLOWEST = 16.0


def upgrade() -> None:
    op.add_column(
        "host_budget",
        sa.Column("slowdown", sa.Float(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "host_budget", sa.Column("slowed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        sa.text(
            """
            UPDATE host_budget
               SET slowdown = LEAST(:slowest, pace_seconds / :first),
                   slowed_at = now(),
                   pace_seconds = LEAST(pace_seconds, :slowest * :first),
                   next_allowed_at = GREATEST(held_until, LEAST(next_allowed_at,
                       now() + make_interval(secs => LEAST(pace_seconds, :slowest * :first))))
             WHERE pace_seconds > :first
            """
        ).bindparams(slowest=SLOWEST, first=FIRST_GAP)
    )


def downgrade() -> None:
    op.drop_column("host_budget", "slowed_at")
    op.drop_column("host_budget", "slowdown")
