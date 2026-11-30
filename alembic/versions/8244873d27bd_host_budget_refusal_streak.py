"""host_budget.refused_streak: refusals since the last success

A refusal used to double one number that was both the cooldown and the
spacing of every later pull (api.hosts). On 2026-11-30 two addresses Workable
was answering stood at 77,760 s, with about nine days of waits before they
were back at the 20 s floor. The spacing now grows only from a refusal right
after an answer, so a spacing past a first refusal's is reset to that (or to
the host's floor when higher): an address with any success reopens now. An
address never accepted keeps its hold and starts at its refusal count, so it
is still probed about daily.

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
    # The host's floor (ingest_host_pace_seconds), so a reset never spaces
    # an address closer than the administrator named.
    pace = f"""GREATEST({_FIRST_COOLDOWN}, COALESCE((
        SELECT (c.value ->> host_budget.host)::float FROM app_config c
        WHERE c.key = 'ingest_host_pace_seconds'), 0))"""
    op.execute(
        f"""
        UPDATE host_budget
           SET next_allowed_at = CASE WHEN ok > 0
                   THEN LEAST(next_allowed_at, now() + make_interval(secs => {pace}))
                   ELSE next_allowed_at END,
               pace_seconds = LEAST(pace_seconds, {pace}),
               refused_streak = CASE WHEN ok = 0 THEN LEAST(refused, 30) ELSE 0 END
         WHERE pace_seconds > {pace} OR (ok = 0 AND refused > 0)
        """
    )


def downgrade() -> None:
    op.drop_column("host_budget", "refused_streak")
