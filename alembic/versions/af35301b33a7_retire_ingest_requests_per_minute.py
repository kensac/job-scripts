"""app_config: retire ingest_requests_per_minute

Revision ID: af35301b33a7
Revises: 1729a933b000
Create Date: 2026-12-14

A cycle's pulls are now budgeted in the slot time of the live ingest
workers (ingest_slot_share, api.sources.pull_budget), and a host's requests
by its own rate and gap (api.hosts), so a fleet-wide request count is no
longer a setting. The setting's stored row goes with its key.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "af35301b33a7"
down_revision: str | None = "1729a933b000"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM app_config WHERE key = 'ingest_requests_per_minute'")


def downgrade() -> None:
    # The key's declared default is its value when no row exists (db.get_config).
    pass
