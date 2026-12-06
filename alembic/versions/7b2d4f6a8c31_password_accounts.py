"""Password accounts: verified addresses, mailed tokens, attempt limits

Additive: one nullable column on user_identities and two new tables.

Revision ID: 7b2d4f6a8c31
Revises: 5e1a7c3d9b20
Create Date: 2026-12-05 14:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7b2d4f6a8c31"
down_revision: Union[str, None] = "5e1a7c3d9b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_identities",
        sa.Column("email_verified_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_table(
        "auth_attempts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("succeeded", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('login', 'signup', 'password_change', 'password_reset')",
            name="auth_attempts_kind",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_auth_attempts_email", "auth_attempts", ["email", "created_at"], unique=False
    )
    op.create_index(
        "idx_auth_attempts_address", "auth_attempts", ["address", "created_at"], unique=False
    )
    op.create_table(
        "account_tokens",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("identity_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("token_hash", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("used_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint("purpose IN ('verify', 'reset')", name="account_tokens_purpose"),
        sa.ForeignKeyConstraint(["identity_id"], ["user_identities.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "idx_account_tokens_identity", "account_tokens", ["identity_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("idx_account_tokens_identity", table_name="account_tokens")
    op.drop_table("account_tokens")
    op.drop_index("idx_auth_attempts_address", table_name="auth_attempts")
    op.drop_index("idx_auth_attempts_email", table_name="auth_attempts")
    op.drop_table("auth_attempts")
    op.drop_column("user_identities", "email_verified_at")
