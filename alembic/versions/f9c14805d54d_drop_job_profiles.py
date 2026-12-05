"""drop job_profiles and its settings

Revision ID: f9c14805d54d
Revises: ad67618d282e
Create Date: 2026-12-05

The job-profile shadow classifier was removed in the release before this one
(#1851): nothing reads or writes the table, and no image that names it may
still run when this does. On 2026-12-05 it held 84,052 rows (43 MB), the
newest from 2026-09-16, when collection was switched off; no filter, board or
ranking ever read them. Dropping a table returns its space at once.

The two settings the removed code read go with it. A classify_job_profiles
task still active would never be claimed again, since no image has a
handler for the kind, and would hold the queue's stall alarm; none was active
on 2026-12-05, and any that is now is cancelled.

The downgrade recreates the table empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f9c14805d54d"
down_revision: str | None = "ad67618d282e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ACCESS EXCLUSIVE on a table nothing reads; a wait means something still
    # does, and a failed start that retries says so better than a hang.
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.drop_table("job_profiles")
    op.execute(
        "DELETE FROM app_config "
        "WHERE key IN ('job_profile_collection_enabled', 'job_profiles_per_cycle')"
    )
    op.execute(
        "UPDATE tasks SET status = 'cancelled', error = 'job profiles were removed', "
        "finished_at = now() "
        "WHERE kind = 'classify_job_profiles' "
        "AND status IN ('pending', 'running', 'awaiting_batch', 'waiting')"
    )


def downgrade() -> None:
    op.create_table(
        "job_profiles",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("content_row_id", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("classifier_version", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("primary_role_family", sa.Text(), nullable=False),
        sa.Column(
            "role_tracks",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("career_stage", sa.Text(), nullable=False),
        sa.Column("employment_type", sa.Text(), nullable=False),
        sa.Column("organization_sector", sa.Text(), nullable=False),
        sa.Column("people_manager", sa.Boolean(), nullable=True),
        sa.Column("company_selectivity", sa.Text(), nullable=False),
        sa.Column("role_selectivity", sa.Text(), nullable=False),
        sa.Column(
            "classified_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("cardinality(role_tracks) <= 2", name="ck_job_profiles_two_tracks"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "content_row_id", "classifier_version", "model", name="uq_job_profiles_derivation"
        ),
    )
    op.create_index(
        "idx_job_profiles_url_classified",
        "job_profiles",
        ["url", sa.literal_column("classified_at DESC")],
        unique=False,
    )
