"""payload_collection_marks, and the claim every payload reference makes

core.payloads.collection deletes payload objects no row names, two runs
apart: a run marks what is unreferenced, a later run deletes what is still
unreferenced. payload_reference_claim(keys) is how a writer keeps the object
it is about to reference: it removes the keys' marks, and refuses (SQLSTATE
55006, object_in_use) a key whose mark the collector has already moved to
deleting. PayloadStore._put calls it before every upload, and the triggers
here call it for every key a written row names, in the writer's transaction,
so a reference copied from another row without an upload is claimed too.

The marks are locked in key order (COLLATE "C"), as the collector takes
them, so two claims or a claim and the collector never wait on each other
in a cycle. While no mark exists every claim is one probe of an empty table.

Statement-level triggers with transition tables: one claim per statement,
not per row. The tasks triggers are per row with a WHEN, so the payload of
a task with no job list is never read. CREATE TRIGGER takes SHARE ROW
EXCLUSIVE for a moment, so it runs under a lock_timeout.

Additive: a new table, a function and triggers. An image older than this
one uploads without claiming; the collector deletes nothing until
payload_collection_mode is set to collect, which is for after every host
runs this release.

Revision ID: 5b1e7c9d2f40
Revises: 60bcde04560f
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5b1e7c9d2f40"
down_revision: str | None = "60bcde04560f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _v3(column: str) -> str:
    return f"'payloads/v3/sha256/' || encode({column}, 'hex') || '.json'"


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

# The keys each table's rows name, as core.payloads.collection.REFERENCES
# reads them. batch_requests is not claimed: no writer gives a request row
# its own bundle reference any more (observability.md).
_STATEMENT_TABLES = {
    "listings": (
        f"SELECT {_v3('o')} FROM new_rows, "
        "LATERAL (VALUES (description_object), (raw_object)) v(o) WHERE o IS NOT NULL"
    ),
    "page_fetches": (
        f"SELECT {_v3('content_object')} FROM new_rows WHERE content_object IS NOT NULL"
    ),
    "batch_result_receipts": (
        f"SELECT {_v3('response_object')} FROM new_rows WHERE response_object IS NOT NULL"
    ),
    "batch_objects": "SELECT 'payloads/v3/sha256/' || sha256 || '.json' FROM new_rows",
}


def _statement_function(table: str, keys: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION payload_references_{table}() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM payload_collection_marks) THEN
    PERFORM payload_reference_claim(ARRAY({keys}));
  END IF;
  RETURN NULL;
END $$;
"""


_TASKS = """
CREATE OR REPLACE FUNCTION payload_references_tasks() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  PERFORM payload_reference_claim(
    ARRAY['payloads/v2/sha256/' || (NEW.payload->'jobs_ref'->>'sha256') || '.json']);
  RETURN NULL;
END $$;
CREATE TRIGGER payload_references_insert AFTER INSERT ON tasks
  FOR EACH ROW WHEN (NEW.payload ? 'jobs_ref')
  EXECUTE FUNCTION payload_references_tasks();
CREATE TRIGGER payload_references_update AFTER UPDATE OF payload ON tasks
  FOR EACH ROW WHEN (NEW.payload ? 'jobs_ref'
    AND NEW.payload->'jobs_ref' IS DISTINCT FROM OLD.payload->'jobs_ref')
  EXECUTE FUNCTION payload_references_tasks();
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
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(_CLAIM)
    for table, keys in _STATEMENT_TABLES.items():
        op.execute(_statement_function(table, keys))
        op.execute(
            f"CREATE TRIGGER payload_references_insert AFTER INSERT ON {table} "
            "REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT "
            f"EXECUTE FUNCTION payload_references_{table}()"
        )
        op.execute(
            f"CREATE TRIGGER payload_references_update AFTER UPDATE ON {table} "
            "REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT "
            f"EXECUTE FUNCTION payload_references_{table}()"
        )
    op.execute(_TASKS)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    for table in (*_STATEMENT_TABLES, "tasks"):
        for event in ("insert", "update"):
            op.execute(f"DROP TRIGGER IF EXISTS payload_references_{event} ON {table}")
        op.execute(f"DROP FUNCTION IF EXISTS payload_references_{table}()")
    op.execute("DROP FUNCTION IF EXISTS payload_reference_claim(text[])")
    op.drop_table("payload_collection_marks")
