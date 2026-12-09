"""payload_collection_marks, and the claim a writer makes before naming a payload

core.payloads.collection deletes payload objects no row names, two runs
apart: a run marks what is unreferenced, a later run deletes what is still
unreferenced. payload_reference_claim(keys) is how a writer keeps the object
it is about to name: it removes the keys' marks, and refuses (SQLSTATE
55006, object_in_use) a key whose mark the collector has already moved to
deleting. The application calls it (core.payloads.objects.claim) before
every upload and before reusing a reference read from another row.

The marks are locked in key order (COLLATE "C"), as the collector takes
them, so two claims or a claim and the collector never wait on each other
in a cycle. While no mark exists every claim is one probe of an empty table.

This revision first shipped with triggers on listings, page_fetches,
batch_result_receipts, batch_objects and tasks. Its CREATE TRIGGER on
listings queued behind an orphaned upsert on 2026-12-09, timed out, and no
container of the roll could start; it never applied anywhere that kept it
(production stayed at 60bcde04560f), so it is replaced in place rather than
superseded. It now takes no lock on any existing table. A database that did
apply the first version keeps triggers that call the same function, which
is harmless; downgrade removes them.

Additive: a new table and a function. An image older than this one uploads
without claiming; the collector deletes nothing until payload_collection_mode
is set to collect, which is for after every host runs this release.

Revision ID: 5b1e7c9d2f40
Revises: 60bcde04560f
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from core.migration_locks import run_locked

revision: str = "5b1e7c9d2f40"
down_revision: str | None = "60bcde04560f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CLAIM = """
CREATE OR REPLACE FUNCTION payload_reference_claim(keys text[]) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
  IF keys IS NULL OR cardinality(keys) = 0
     OR NOT EXISTS (SELECT 1 FROM payload_collection_marks) THEN
    RETURN;
  END IF;
  DELETE FROM payload_collection_marks WHERE key IN (
    SELECT key FROM payload_collection_marks
    WHERE key = ANY(keys) AND deleting_since IS NULL
    ORDER BY key COLLATE "C" FOR UPDATE);
  -- A new statement, so a new snapshot: a mark the collector moved to
  -- deleting while the delete above waited on it is seen here.
  IF EXISTS (SELECT 1 FROM payload_collection_marks WHERE key = ANY(keys)) THEN
    RAISE EXCEPTION 'payload object is being collected'
      USING ERRCODE = 'object_in_use',
            HINT = 'Upload it again once the collection batch has finished.';
  END IF;
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "payload_collection_marks",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("last_modified", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column(
            "marked_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("armed_xmax", sa.BigInteger(), nullable=True),
        sa.Column("deleting_since", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )
    op.execute(_CLAIM)


# The first version's triggers, on a database that applied it.
_FIRST_VERSION_TABLES = (
    "listings",
    "page_fetches",
    "batch_result_receipts",
    "batch_objects",
    "tasks",
)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        conn = op.get_bind().connection.driver_connection
        for table in _FIRST_VERSION_TABLES:
            run_locked(
                conn,
                [
                    f"DROP TRIGGER IF EXISTS payload_references_insert ON {table}",
                    f"DROP TRIGGER IF EXISTS payload_references_update ON {table}",
                ],
                tables=[table],
            )
    for table in _FIRST_VERSION_TABLES:
        op.execute(f"DROP FUNCTION IF EXISTS payload_references_{table}()")
    op.execute("DROP FUNCTION IF EXISTS payload_reference_claim(text[])")
    op.drop_table("payload_collection_marks")
