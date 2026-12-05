"""imap_mailboxes and imap_folder_cursors: mail read over IMAP

Revision ID: 72db01cf475a
Revises: d4aacf84d28d
Create Date: 2026-12-05

A second live mail source beside Gmail OAuth: a mailbox a person connects
with a host, a TLS mode, a username and an app password
(api.mail.imap_accounts), read by tasks.mail.imap_sync. Two new tables and
nothing else, so the migration is additive.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "72db01cf475a"
down_revision: str | None = "d4aacf84d28d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str, *, now: bool = False) -> sa.Column:
    if now:
        return sa.Column(
            name,
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        )
    return sa.Column(name, postgresql.TIMESTAMP(timezone=True), nullable=True)


def upgrade() -> None:
    op.create_table(
        "imap_mailboxes",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("security", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_enc", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "folders", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        _timestamp("connected_at", now=True),
        _timestamp("synced_at"),
        _timestamp("auth_failed_at"),
        sa.Column("auth_error", sa.Text(), nullable=True),
        _timestamp("connection_failed_at"),
        sa.Column("connection_error", sa.Text(), nullable=True),
        _timestamp("updated_at", now=True),
        sa.CheckConstraint("security IN ('tls', 'starttls')", name="ck_imap_mailboxes_security"),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name="ck_imap_mailboxes_port"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "imap_folder_cursors",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("folder", sa.Text(), nullable=False),
        sa.Column("uidvalidity", sa.BigInteger(), nullable=True),
        sa.Column("high_uid", sa.BigInteger(), nullable=True),
        sa.Column("sweep_below", sa.BigInteger(), nullable=True),
        _timestamp("sweep_completed_at"),
        _timestamp("uidvalidity_changed_at"),
        _timestamp("opened_at"),
        _timestamp("failed_at"),
        sa.Column("error", sa.Text(), nullable=True),
        _timestamp("updated_at", now=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["imap_mailboxes.user_id"],
            name="imap_folder_cursors_user_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "folder"),
    )


def downgrade() -> None:
    op.drop_table("imap_folder_cursors")
    op.drop_table("imap_mailboxes")
