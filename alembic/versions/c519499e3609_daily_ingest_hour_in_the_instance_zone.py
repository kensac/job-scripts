"""daily_ingest_hour in the instance time zone

Revision ID: c519499e3609
Revises: a9c3e5f70b12
Create Date: 2026-12-05 14:30:00.000000

daily_ingest_hour_eastern becomes daily_ingest_hour, read in the new
time_zone setting, whose default is UTC. An instance that already ran keeps
its hour and the zone that hour meant: its value moves to the new key, and
time_zone is set to America/New_York, the zone every release before this one
read it in. A new instance has no row yet when migrations run, so it gets
the defaults from the startup seed.

Both inserts run before the seed, which adds a default only where no row
exists. The old row goes in the same step: an image from before this
release, still running during a roll, then reads its own default of 17 for
the old key until it is replaced.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "c519499e3609"
down_revision: Union[str, None] = "a9c3e5f70b12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO app_config (key, value)
        SELECT 'daily_ingest_hour', value FROM app_config
        WHERE key = 'daily_ingest_hour_eastern'
        ON CONFLICT (key) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO app_config (key, value)
        SELECT 'time_zone', '"America/New_York"'::jsonb FROM app_config
        WHERE key = 'daily_ingest_hour_eastern'
        ON CONFLICT (key) DO NOTHING
        """
    )
    op.execute("DELETE FROM app_config WHERE key = 'daily_ingest_hour_eastern'")


def downgrade() -> None:
    op.execute(
        """
        INSERT INTO app_config (key, value)
        SELECT 'daily_ingest_hour_eastern', value FROM app_config
        WHERE key = 'daily_ingest_hour'
        ON CONFLICT (key) DO NOTHING
        """
    )
    op.execute("DELETE FROM app_config WHERE key IN ('daily_ingest_hour', 'time_zone')")
