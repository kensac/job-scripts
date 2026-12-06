"""tasks: index the pending ingest pulls by host

Revision ID: 3c8e5b1d7a92
Revises: af5e1f1cc76e
Create Date: 2026-12-06

Every posting read asks whether a pull is waiting on its host
(api.hosts.take_read, _PULL_WAITING): pending, ingest_source, payload host.
Without an index that probe walks every pending task through
idx_tasks_status and reads each one's heap row, so its cost grows with the
queue. With 750 pending pulls on the production copy (production's count on
2026-12-06) a read for a host with no pull waiting took 4.2 ms and 517
buffers; with this index, 0.03 ms and 1 buffer. Reads run about 20k a day.
The overdue-pulls alert and the scheduler's pending check read the same rows
through it.

Partial on pending pulls, so it holds only the queue, not the 740k finished
pulls. Built CONCURRENTLY so the build never blocks writes to tasks, under a
lock timeout, after dropping an INVALID index an interrupted build left
behind (bd1e66f153c3 is the pattern).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3c8e5b1d7a92"
down_revision: Union[str, None] = "af5e1f1cc76e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NAME = "idx_tasks_pending_ingest_host"

_INVALID = sa.text(
    "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
    f"WHERE c.relname = '{_NAME}' AND NOT i.indisvalid"
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        # A judgment, not a measurement: a start can afford a minute for the
        # transactions in flight, and past that the wait is not ending.
        op.execute("SET lock_timeout = '60s'")
        if op.get_bind().execute(_INVALID).first():
            op.execute(f"DROP INDEX CONCURRENTLY {_NAME}")
        op.create_index(
            _NAME,
            "tasks",
            [sa.literal_column("(payload->>'host')")],
            unique=False,
            postgresql_where=sa.text("kind = 'ingest_source' AND status = 'pending'"),
            postgresql_concurrently=True,
            if_not_exists=True,
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(_NAME, table_name="tasks", postgresql_concurrently=True, if_exists=True)
