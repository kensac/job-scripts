"""retire the finished storage moves

Revision ID: 675cf37bcdc8
Revises: f9c14805d54d
Create Date: 2026-12-06

Three tasks moved data written before its current shape: page text and
receipt responses still inline into object storage (tier_page_text,
move_receipt_responses), and each batch bundle's fields off its member rows
onto batch_objects (consolidate_batch_objects). All three finished on the
live instance (2026-12-06: no inline page text, no inline response, the
consolidation's last run in phase done), and their code is removed with
api.data_level, the gate they waited on.

No image from this one on registers the three kinds, so a task of one left
pending or running would wait for a worker that never comes and hold the
queue's stall alarm. Each is cancelled with the reason. The two settings that
switched the moves off go with them.

The worker_status.data_level columns stay: an older image's heartbeat names
them, and a roll runs both images at once.

The downgrade restores nothing: an older image re-seeds its settings at start
and schedules its own moves, which find nothing to move.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "675cf37bcdc8"
down_revision: str | None = "f9c14805d54d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE tasks SET status = 'cancelled', finished_at = now(), "
        "error = 'kind retired: the storage move it ran is finished' "
        "WHERE kind IN ('tier_page_text', 'move_receipt_responses', 'consolidate_batch_objects') "
        "AND status IN ('pending', 'running', 'awaiting_batch', 'waiting')"
    )
    op.execute(
        "DELETE FROM app_config "
        "WHERE key IN ('page_text_move_enabled', 'receipt_response_move_enabled')"
    )


def downgrade() -> None:
    pass
