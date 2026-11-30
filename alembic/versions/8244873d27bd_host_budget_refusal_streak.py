"""host_budget.refused_streak: refusals since the last success

A refusal used to double one number that was both the cooldown and the
spacing of every later pull (api.hosts). On 2026-11-30 two addresses Workable
was answering stood at 77,760 s, with about nine days of waits before they
were back at the 20 s floor. The cooldown now doubles with the streak and the
spacing stops at it, so a gap that the old rule pushed past a first refusal's
cooldown is reset: an address with any success reopens now at that cooldown.
An address never accepted keeps its gap and starts at its refusal count, so
it is still probed about daily rather than relearning from 30 s.

Additive: a column with a default, and a reset of derived pacing state that
every refusal and success rewrites.

Revision ID: 8244873d27bd
Revises: a7c3e91b5d20
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8244873d27bd"
down_revision: str | None = "a7c3e91b5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# api.hosts.REFUSED_MIN_SECONDS, the first refusal's cooldown, as of this
# revision.
_FIRST_COOLDOWN = 30


def upgrade() -> None:
    op.add_column(
        "host_budget",
        sa.Column("refused_streak", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.execute(
        f"""
        UPDATE host_budget
           SET pace_seconds = {_FIRST_COOLDOWN},
               next_allowed_at = LEAST(next_allowed_at, now() + interval '{_FIRST_COOLDOWN} seconds')
         WHERE ok > 0 AND pace_seconds > {_FIRST_COOLDOWN}
        """
    )
    op.execute("UPDATE host_budget SET refused_streak = LEAST(refused, 30) WHERE ok = 0")


def downgrade() -> None:
    op.drop_column("host_budget", "refused_streak")
