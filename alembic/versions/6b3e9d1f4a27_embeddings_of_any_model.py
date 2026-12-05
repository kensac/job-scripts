"""Embeddings of whatever model the instance's endpoint serves

Postings are embedded through one configured endpoint (the app_config key
embedding_endpoint), whose model may be any width, so posting_embeddings.
embedding and ranking_models.weights take a halfvec of any width rather than
768. Each vector still carries its own width, and its model's name: readers
compare only vectors of the configured model.

Dropping the type modifier rewrites nothing: the column keeps its type, and
PostgreSQL relabels it without a cast (ALTER TABLE skips the rewrite when the
new type is the old one with no typmod coercion), so on 2.1M rows and 4.5 GB
(production, 2026-12-05) this is a catalog change under a brief ACCESS
EXCLUSIVE lock. Neither column has an index.

embedding_models records each model's width and document prefix from its
first vectors (tasks.derivations.posting_embeddings.storage.register), so a
model that answers another width, or a prefix changed under the same name,
is refused rather than mixed with what is stored. The model the fleet has
embedded with until now is recorded here, and named as the endpoint, when
its vectors are held.

The paid sweep's and the fleet sweep's settings go: embed_postings_per_cycle
(the sweep is removed) and local_embedding_enabled (an endpoint with no model
is off). local_embed_batch becomes embedding_batch, keeping its value. An
image still on the fleet reads its seeded default for a key with no row.

Revision ID: 6b3e9d1f4a27
Revises: 72db01cf475a
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6b3e9d1f4a27"
down_revision: str | None = "72db01cf475a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A long read of either table (a taste fit reads 20,000 vectors) holds
    # off the ACCESS EXCLUSIVE lock; give up and retry the start rather than
    # queue every reader behind the wait.
    op.execute("SET LOCAL lock_timeout = '60s'")
    op.execute("ALTER TABLE posting_embeddings ALTER COLUMN embedding TYPE halfvec")
    op.execute("ALTER TABLE ranking_models ALTER COLUMN weights TYPE halfvec")
    op.create_table(
        "embedding_models",
        sa.Column("model", sa.Text(), primary_key=True),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("document_prefix", sa.Text(), nullable=False),
        sa.Column(
            "first_embedded_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("dimensions > 0", name="ck_embedding_models_dimensions"),
    )
    # What the fleet's sweep has embedded with until now: nomic-embed-text-v1.5,
    # 768 wide, every text after its "search_document: " prefix (the removed
    # core.derivations.local_embeddings). Recorded, and set as the endpoint
    # when there is none yet, so an instance holding those vectors keeps
    # embedding and reading them as before, through the llama-servers its
    # workers name (an endpoint with no url), and a setting that disagrees
    # with them is refused rather than mixed in.
    op.execute(
        "INSERT INTO embedding_models (model, dimensions, document_prefix) "
        "SELECT 'nomic-embed-text-v1.5', 768, 'search_document: ' "
        "WHERE EXISTS (SELECT 1 FROM posting_embeddings "
        "WHERE model = 'nomic-embed-text-v1.5')"
    )
    op.execute(
        "INSERT INTO app_config (key, value) "
        "SELECT 'embedding_endpoint', jsonb_build_object('url', '', "
        "'model', 'nomic-embed-text-v1.5', 'document_prefix', 'search_document: ', "
        "'chunk_chars', 6000) "
        "WHERE EXISTS (SELECT 1 FROM embedding_models) "
        "ON CONFLICT (key) DO NOTHING"
    )
    op.execute(
        "INSERT INTO app_config (key, value) "
        "SELECT 'embedding_batch', value FROM app_config WHERE key = 'local_embed_batch' "
        "ON CONFLICT (key) DO NOTHING"
    )
    op.execute(
        "DELETE FROM app_config WHERE key IN "
        "('local_embed_batch', 'local_embedding_enabled', 'embed_postings_per_cycle')"
    )


def downgrade() -> None:
    op.drop_table("embedding_models")
    # Refuses while a vector of another width is stored, which is the point.
    op.execute("ALTER TABLE ranking_models ALTER COLUMN weights TYPE halfvec(768)")
    op.execute("ALTER TABLE posting_embeddings ALTER COLUMN embedding TYPE halfvec(768)")
