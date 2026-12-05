"""Prices an administrator sets for models no provider datasheet lists

An OpenAI-compatible endpoint a person or the instance brings, or a local
model, has no datasheet in core.providers, so its calls were recorded with no
cost. A call to a model with no price is now refused before it is made, and
this table is where its price is set (PUT /admin/model-prices/{model}),
appended per change so each call is priced at the row in force when it ran.

Revision ID: c3d9e5f7a812
Revises: b7e2c4a91f30
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c3d9e5f7a812"
down_revision: str | None = "b7e2c4a91f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_prices",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("rate_in", sa.Numeric(), nullable=False),
        sa.Column("rate_out", sa.Numeric(), nullable=False),
        sa.Column("rate_cached_in", sa.Numeric(), nullable=True),
        sa.Column(
            "effective_from",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("set_by", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "rate_in >= 0 AND rate_out >= 0 AND (rate_cached_in IS NULL OR rate_cached_in >= 0)",
            name="ck_model_prices_rates",
        ),
        sa.CheckConstraint("btrim(model) <> ''", name="ck_model_prices_model"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_model_prices_model_effective",
        "model_prices",
        ["model", "effective_from", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_model_prices_model_effective", table_name="model_prices")
    op.drop_table("model_prices")
