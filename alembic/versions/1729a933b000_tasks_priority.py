"""tasks.priority: whether a person is waiting on a task

The claim counts each level as due a head start earlier
(api.task_priority). A constant default, so adding the column rewrites no
row: PostgreSQL keeps the default in the catalog and every existing task
reads it as 0, background. The ALTER still takes ACCESS EXCLUSIVE on tasks
for an instant, so it goes through run_locked.

Additive. An older image inserts without naming the column and gets 0, and
its claim ignores the column, so a mixed fleet claims a person's task
behind the backlog on an old host and ahead of it on a new one.

Revision ID: 1729a933b000
Revises: 8e4b2d7a91c3
Create Date: 2026-12-13
"""

from collections.abc import Sequence

from alembic import op

from core.migration_locks import run_locked

revision: str = "1729a933b000"
down_revision: str | None = "8e4b2d7a91c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        run_locked(
            op.get_bind().connection.driver_connection,
            ["ALTER TABLE tasks ADD COLUMN IF NOT EXISTS priority smallint NOT NULL DEFAULT 0"],
            tables=["tasks"],
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        run_locked(
            op.get_bind().connection.driver_connection,
            ["ALTER TABLE tasks DROP COLUMN IF EXISTS priority"],
            tables=["tasks"],
        )
