"""Publish form tables in place of the earlier recipe tables

The channel that published a reader's table now carries form tables
(api.apply.tables): one row per publish with the table's canonical bytes,
and at most one enabled row per system. The earlier recipe store's four
tables go with the format they held, which no extension reads any more.

Not additive: it drops extension_recipes, extension_recipe_frames,
extension_recipe_chunks and extension_recipe_uploads. All four were empty in
production when this was written (read 2026-12-05), and a drop cannot refuse
to apply.

Revision ID: 833d32c567e1
Revises: b3d5f7a9c1e4
Create Date: 2026-12-05 23:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "833d32c567e1"
down_revision: str | None = "b3d5f7a9c1e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '60s'")
    for table in (
        "extension_recipes",
        "extension_recipe_frames",
        "extension_recipe_chunks",
        "extension_recipe_uploads",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.create_table(
        "extension_tables",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("revision", sa.Text(), nullable=False),
        sa.Column("body", postgresql.BYTEA(), nullable=False),
        sa.Column("published_by", sa.Text(), nullable=True),
        sa.Column(
            "published_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("system", "revision", name="uq_extension_tables_system_revision"),
    )
    op.create_index(
        "uq_extension_tables_enabled_system",
        "extension_tables",
        ["system"],
        unique=True,
        postgresql_where=sa.text("enabled"),
    )


def downgrade() -> None:
    raise RuntimeError("the earlier recipe store's format is no longer read")
