"""Stamp each task with its payload version, and each worker with what it reads

tasks.payload_version is the shape of a task's payload as its kind's
writers declared it (core.payload_versions); a worker claims a task only at
a version its image reads, so during a roll neither image reads a payload
written for the other's shape. Every existing task is version 1, which is
what the column's default gives it: since PostgreSQL 11 an added column
with a constant default is a catalog entry, so the 1.18M rows of tasks are
not rewritten. ADD COLUMN still takes ACCESS EXCLUSIVE for that moment,
and tasks is a busy table, so it goes through run_locked.

worker_status.payload_reads is the versions of each kind a worker's image
reads, and payload_reads_release the release that wrote it: an older image
rewrites release and leaves payload_reads as the last newer image set it,
so the report holds only while the two agree, as capabilities_release does.
worker_status is not a busy table; its columns are nullable without a
default, a catalog change.

Additive. An image older than this one inserts without naming the column
and gets version 1, which is every shape it writes; it claims without
reading the column, as it did before.

Revision ID: 8e4b2d7a91c3
Revises: 9208d2501125
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from core.migration_locks import run_locked

revision: str = "8e4b2d7a91c3"
down_revision: str | None = "9208d2501125"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        run_locked(
            op.get_bind().connection.driver_connection,
            [
                "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS payload_version integer "
                "NOT NULL DEFAULT 1"
            ],
            tables=["tasks"],
        )
    op.add_column(
        "worker_status",
        sa.Column("payload_reads", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("worker_status", sa.Column("payload_reads_release", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("worker_status", "payload_reads_release")
    op.drop_column("worker_status", "payload_reads")
    with op.get_context().autocommit_block():
        run_locked(
            op.get_bind().connection.driver_connection,
            ["ALTER TABLE tasks DROP COLUMN IF EXISTS payload_version"],
            tables=["tasks"],
        )
