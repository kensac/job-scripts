"""Delete an account in the background, and keep its spend

A person can delete their own account, and an administrator can delete a
person (api.accounts.deletion). The request marks the account
(`users.deleting_at`), which refuses it everywhere at once, and a worker
deletes its rows in short batches (tasks.account_deletion).
`account_deletions` records each deletion by id, who made it and when it
finished, and what lies outside the database: the objects their resume
uploads stored and the provider grants to revoke.

A deleted person's spend stays, without them. model_calls.user_id becomes ON
DELETE SET NULL (it cascaded), and ai_batches may hold a 'user' payer with no
id. The worker clears both in batches before it deletes the person, so the
foreign key's action is a safety net that finds nothing.

Safe beside an older image: the column and the table start empty, an older
image never reads or writes them, and the relaxed constraints admit every row
the old ones did. The foreign key is replaced NOT VALID and validated after,
and each catalog change gives up after a lock timeout rather than queueing
every writer behind it; the start that failed is retried.

Revision ID: 7fc7ed056bc5
Revises: afcfe7d614a5
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7fc7ed056bc5"
down_revision: str | None = "afcfe7d614a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAYER_OLD = "payer IN ('fleet', 'user', 'managed_board') AND (payer = 'fleet') = (payer_id IS NULL)"
_PAYER_NEW = (
    "payer IN ('fleet', 'user', 'managed_board') "
    "AND (payer <> 'fleet' OR payer_id IS NULL) "
    "AND (payer <> 'managed_board' OR payer_id IS NOT NULL)"
)


def upgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    op.add_column(
        "users", sa.Column("deleting_at", postgresql.TIMESTAMP(timezone=True), nullable=True)
    )
    op.create_table(
        "account_deletions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "blob_keys",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "revocations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("rows_deleted_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("finished_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_account_deletions_unfinished",
        "account_deletions",
        ["id"],
        unique=False,
        postgresql_where=sa.text("finished_at IS NULL"),
    )
    op.drop_constraint("model_calls_user_id_fkey", "model_calls", type_="foreignkey")
    op.execute(
        "ALTER TABLE model_calls ADD CONSTRAINT model_calls_user_id_fkey "
        "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL NOT VALID"
    )
    op.drop_constraint("ck_ai_batches_payer", "ai_batches", type_="check")
    op.execute(f"ALTER TABLE ai_batches ADD CONSTRAINT ck_ai_batches_payer CHECK ({_PAYER_NEW}) NOT VALID")
    op.execute("RESET lock_timeout")
    op.execute("ALTER TABLE model_calls VALIDATE CONSTRAINT model_calls_user_id_fkey")
    op.execute("ALTER TABLE ai_batches VALIDATE CONSTRAINT ck_ai_batches_payer")


def downgrade() -> None:
    op.drop_constraint("ck_ai_batches_payer", "ai_batches", type_="check")
    op.create_check_constraint("ck_ai_batches_payer", "ai_batches", _PAYER_OLD)
    op.drop_constraint("model_calls_user_id_fkey", "model_calls", type_="foreignkey")
    op.create_foreign_key(
        "model_calls_user_id_fkey", "model_calls", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_index("idx_account_deletions_unfinished", table_name="account_deletions")
    op.drop_table("account_deletions")
    op.drop_column("users", "deleting_at")
