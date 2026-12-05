"""Accounts: identities and sessions

Every existing user was created by the trusted proxy from the subject it
forwarded, which users.sub holds, so each gets a 'proxy' identity for it.
That identity is how a sign-in that carries the same subject finds the
existing person. The backfill is one INSERT over users (3 rows on production, 2026-12-05) and is
idempotent, so a start that died after it can run it again.

Revision ID: 5e1a7c3d9b20
Revises: d4aacf84d28d
Create Date: 2026-12-05 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e1a7c3d9b20"
down_revision: Union[str, None] = "d4aacf84d28d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_identities",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('proxy', 'password', 'oidc')", name="user_identities_kind"
        ),
        sa.CheckConstraint(
            "(kind = 'password') = (password_hash IS NOT NULL)",
            name="user_identities_password_hash",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "issuer", "subject"),
    )
    op.create_index("idx_user_identities_user", "user_identities", ["user_id"], unique=False)
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_used_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("revoked_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("idx_user_sessions_user", "user_sessions", ["user_id"], unique=False)
    op.execute(
        "INSERT INTO user_identities (user_id, kind, issuer, subject, created_at) "
        "SELECT id, 'proxy', '', sub, created_at FROM users "
        "ON CONFLICT (kind, issuer, subject) DO NOTHING"
    )


def downgrade() -> None:
    op.drop_index("idx_user_sessions_user", table_name="user_sessions")
    op.drop_table("user_sessions")
    op.drop_index("idx_user_identities_user", table_name="user_identities")
    op.drop_table("user_identities")
