"""Drop job_embeddings, and the tasks of the embedding kinds no image runs

job_embeddings held the vectors the removed paid sweep (embed_postings_batch)
bought with text-embedding-3-small: 220,648 rows, 1.8 GB (production,
2026-12-05). Since 6b3e9d1f4a27 (#1880) nothing reads or writes it, and
this runs once every image on the fleet is that release or later, so no
running image names it. No foreign key points at it.

embed_postings_batch and embed_postings_local are no longer registered, so a
task of either kind left pending (a run the reaper requeued while its worker
rolled) would wait for a worker that never comes. Each is cancelled with the
reason.

Downgrade recreates the table empty: the vectors are not kept, and nothing
on any image this downgrades to reads them.

Revision ID: 8c4f2a6d1e93
Revises: 8d2f6b0c4e19
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8c4f2a6d1e93"
down_revision: str | None = "8d2f6b0c4e19"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE tasks SET status = 'cancelled', finished_at = now(), "
        "error = 'kind retired: postings are embedded by embed_postings' "
        "WHERE kind IN ('embed_postings_batch', 'embed_postings_local') "
        "AND status IN ('pending', 'running')"
    )
    op.drop_table("job_embeddings")


def downgrade() -> None:
    op.execute(
        """
        CREATE TABLE job_embeddings (
            url text PRIMARY KEY,
            embedding vector(1536) NOT NULL,
            model text NOT NULL,
            content_hash text,
            created_at timestamptz NOT NULL DEFAULT now(),
            content_row_id bigint
        )
        """
    )
