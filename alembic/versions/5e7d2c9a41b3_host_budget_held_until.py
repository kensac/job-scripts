"""host_budget.held_until: the end of the hold a refusal streak set

A refusal that arrives while its address is already held off came from a
request that did not wait for the slot, or from a pull in flight when the
first refusal landed (api.hosts.refused). Telling it apart needs the end of
the hold the streak set, which next_allowed_at cannot say: taking a slot
moves it too.

Until this revision each such refusal restarted a hold as long as
host_pace_cap_seconds. Posting reads, which take no slot, kept every
Workday address held for a day at a time from 2026-12-01, with refusal
streaks up to 1,873, while the 739 Workday pulls that alone could end a
streak waited to be claimed. Those streaks count refusals this revision no
longer counts, so an address the host has accepted before (ok > 0) has its
streak and its hold released and is probed at once; a refusal then starts a
new streak at the first cooldown. An address never accepted keeps its hold,
now recorded as held_until.

Additive: a nullable column, and a reset of derived pacing state that every
refusal and success rewrites.

Revision ID: 5e7d2c9a41b3
Revises: c3a8e1f05b27
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "5e7d2c9a41b3"
down_revision: str | None = "c3a8e1f05b27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "host_budget", sa.Column("held_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        """
        UPDATE host_budget
           SET next_allowed_at = LEAST(next_allowed_at, now()), refused_streak = 0
         WHERE ok > 0 AND refused_streak > 0
        """
    )
    op.execute(
        """
        UPDATE host_budget SET held_until = next_allowed_at
         WHERE refused_streak > 0 AND next_allowed_at > now()
        """
    )


def downgrade() -> None:
    op.drop_column("host_budget", "held_until")
