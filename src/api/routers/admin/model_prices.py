"""Prices for models no provider datasheet lists, set by an administrator.

A datasheet in core.providers is reviewed, dated code. A model it does not
list (an OpenAI-compatible endpoint a person or the instance brings, a local
model) is priced here instead, as data, and core.pricing reads it in both of
its renderings. A model priced by neither is refused before any call to it
(core.pricing.UnpricedModel), so it never runs uncounted.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import db
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import count_of, require_admin
from core.providers import registry

router = APIRouter()


class ModelPriceEntry(BaseModel):
    """A model's price in force now, USD per million tokens. A null cached
    rate bills cache hits at the input rate. `changes` counts every price
    the model has had, this one included. `datasheet_priced` marks a model a
    provider datasheet has listed since: the datasheet bills it, not this."""

    model: str
    rate_in_per_mtok: float
    rate_out_per_mtok: float
    rate_cached_in_per_mtok: float | None
    effective_from: datetime.datetime
    note: str
    set_by: int | None
    changes: int
    datasheet_priced: bool


class ModelPrices(BaseModel):
    """A connection (api.connections), by model name."""

    nodes: list[ModelPriceEntry]
    page_info: PageInfo
    total_count: int


class ModelPriceBody(BaseModel):
    """A new price, from now. Money is a number here as everywhere in the
    API; it is stored as the decimal its shortest spelling names."""

    rate_in_per_mtok: float = Field(ge=0, allow_inf_nan=False)
    rate_out_per_mtok: float = Field(ge=0, allow_inf_nan=False)
    rate_cached_in_per_mtok: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    note: str = Field(default="", max_length=500)


# The latest row per model that is in force now, and how many it has had.
_CURRENT = """
    SELECT DISTINCT ON (model) model, rate_in, rate_out, rate_cached_in, effective_from,
           note, set_by, count(*) OVER (PARTITION BY model) AS changes
    FROM model_prices
    WHERE effective_from <= now()
    ORDER BY model, effective_from DESC, id DESC
"""

_BY_MODEL = Keyset(
    sort="model", sort_type="text", tie="model", tie_type="text", descending=False, nullable=False
)


def _entry(row: dict[str, Any]) -> ModelPriceEntry:
    cached = row["rate_cached_in"]
    return ModelPriceEntry(
        model=row["model"],
        rate_in_per_mtok=float(row["rate_in"]),
        rate_out_per_mtok=float(row["rate_out"]),
        rate_cached_in_per_mtok=float(cached) if cached is not None else None,
        effective_from=row["effective_from"],
        note=row["note"],
        set_by=row["set_by"],
        changes=row["changes"],
        datasheet_priced=registry.model(row["model"]) is not None,
    )


@router.get("/model-prices")
def list_model_prices(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_admin),
) -> ModelPrices:
    """Every model an administrator has priced, with the price in force now."""
    query: dict[str, Any] = {}
    position = decode_cursor(after, query) if after else None
    args: dict[str, Any] = {"limit": first + 1}
    total = count_of(f"SELECT count(*) AS c FROM ({_CURRENT}) p")
    rows = db.query(
        f"SELECT * FROM ({_CURRENT}) p WHERE {_BY_MODEL.after(position, args)} "
        f"ORDER BY {_BY_MODEL.order_by()} LIMIT %(limit)s",
        args,
    )
    nodes, page_info = page_of(
        [_entry(r) for r in rows], first, query, lambda e: position_of(e.model, e.model)
    )
    return ModelPrices(nodes=nodes, page_info=page_info, total_count=total)


@router.put("/model-prices/{model:path}")
def put_model_price(
    model: str, body: ModelPriceBody, user: AuthedUser = Depends(require_admin)
) -> ModelPriceEntry:
    """Price `model` from now on. Earlier calls keep the price they were
    recorded at; a new row is appended rather than the old one changed, so
    the price any call ran at stays readable. A model a datasheet lists is
    refused: its price is reviewed code, and two prices for one name would
    price its calls twice over."""
    # Kept as sent: a call is priced by the model name exactly as it is
    # configured, so a trimmed copy would price a different name.
    name = model
    if not name.strip():
        raise refuse(400, "INVALID_MODEL", "name the model to price")
    if registry.model(name) is not None:
        raise refuse(
            409,
            "DATASHEET_PRICED",
            f"{name} is priced by the {registry.provider_of(name)} datasheet "
            "in core.providers; change it there",
        )
    cached = body.rate_cached_in_per_mtok
    db.execute(
        "INSERT INTO model_prices (model, rate_in, rate_out, rate_cached_in, note, set_by) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (
            name,
            Decimal(str(body.rate_in_per_mtok)),
            Decimal(str(body.rate_out_per_mtok)),
            Decimal(str(cached)) if cached is not None else None,
            body.note.strip(),
            user.id,
        ),
    )
    row = db.query_one(f"SELECT * FROM ({_CURRENT}) p WHERE model = %s", (name,))
    assert row is not None
    return _entry(row)
