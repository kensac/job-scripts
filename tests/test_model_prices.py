"""A model no datasheet lists is priced by an administrator, as data, and a
call to a model priced by neither is refused before it is made. None of these
calls is ever counted as free."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel

from api import crypto, db, model_choice
from api.ai import live_calls
from api.budget import entitlements
from api.routers.admin.model_prices import ModelPriceBody
from core import pricing, routing
from core.providers.spec import StructuredOutput
from core.routing import TaskShape
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import user_id_for_subject

LOCAL = "acme/local-llm-8b"


def _price(model: str, rate_in: str, rate_out: str, *, hours_ago: int = 0, cached=None) -> None:
    db.execute(
        "INSERT INTO model_prices (model, rate_in, rate_out, rate_cached_in, effective_from) "
        "VALUES (%s, %s, %s, %s, now() - make_interval(hours => %s))",
        (model, rate_in, rate_out, cached, hours_ago),
    )


class _Answer(BaseModel):
    ok: bool


def _cfg(model: str) -> model_choice.AIConfig:
    return model_choice.AIConfig(
        provider="openai_compatible",
        api_key="k",
        key_source="byo",
        model=model,
        base_url="https://llm.example.com/v1",
    )


@pytest.mark.asyncio
async def test_a_call_to_an_unpriced_model_is_refused_before_it_is_made(monkeypatch):
    sent = []

    async def wire(cfg, instructions, input_text, response_model, timeout):
        sent.append(cfg.model)
        return _Answer(ok=True), {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}

    monkeypatch.setattr(live_calls, "_parse", wire)
    with pytest.raises(pricing.UnpricedModel) as refused:
        await live_calls.parse(_cfg(LOCAL), "say ok", "", _Answer)
    assert sent == []
    message = str(refused.value)
    assert LOCAL in message and f"/v1/admin/model-prices/{LOCAL}" in message
    assert "model-prices/llama%203%3F" in pricing.unpriced_message("llama 3?")

    # Priced at zero, it runs, and zero is a price rather than an unknown.
    _price(LOCAL, "0", "0")
    answer, _usage = await live_calls.parse(_cfg(LOCAL), "say ok", "", _Answer)
    assert answer == _Answer(ok=True) and sent == [LOCAL]
    assert pricing.estimate_cost_usd(LOCAL, 1_000_000, 1_000_000) == Decimal(0)


def test_an_owner_price_bills_at_the_row_in_force_when_the_call_ran():
    _price(LOCAL, "1", "2", hours_ago=48)
    _price(LOCAL, "3", "4", hours_ago=1, cached="0.5")
    now = datetime.datetime.now(datetime.UTC)
    earlier = pricing.estimate_cost_usd(
        LOCAL, 1_000_000, 1_000_000, at=now - datetime.timedelta(hours=24)
    )
    assert earlier == Decimal(3)
    assert pricing.estimate_cost_usd(LOCAL, 1_000_000, 1_000_000) == Decimal(7)
    # Cached input at the cached rate, and no batch lane: batched bills as sync.
    assert pricing.estimate_cost_usd(
        LOCAL, 1_000_000, 0, cached_tokens=1_000_000, batched=True
    ) == Decimal("0.5")
    # A cache write an endpoint reports bills at the input rate, never unpriced.
    assert pricing.estimate_cost_usd(LOCAL, 1_000_000, 0, cache_write_tokens=1_000_000) == Decimal(
        3
    )
    # Before its first price the model had none.
    assert pricing.estimate_cost_usd(LOCAL, 1, 1, at=now - datetime.timedelta(hours=100)) is None


@pytest.mark.parametrize(
    ("prompt", "completion", "cached", "batched"),
    [(1_000_000, 250_000, 400_000, False), (3, 7, 1, True), (1_000_000, -100, 2_000_000, False)],
)
def test_sql_and_python_agree_on_an_owner_price(prompt, completion, cached, batched):
    """The SQL rendering reads the owner's row through OWNER_PRICE_SQL, the
    statement the Python one reads it through, and binds it into cost_sql."""
    _price(LOCAL, "1", "2", hours_ago=48)
    _price(LOCAL, "0.6", "2.4", hours_ago=1, cached="0.15")
    lateral = pricing.OWNER_PRICE_SQL.format(model="%(model)s", at="now()")
    expr = pricing.cost_sql(
        model_rate_in="p.rate_in",
        model_rate_out="p.rate_out",
        model_rate_cached_in="COALESCE(p.rate_cached_in, p.rate_in)",
        batch_rate="1",
        prompt="%(prompt)s::bigint",
        completion="%(completion)s::bigint",
        cached="%(cached)s::bigint",
        batched="%(batched)s::boolean",
    )
    row = db.query_one(
        f"SELECT {expr} AS cost FROM ({lateral}) p",
        {
            "model": LOCAL,
            "prompt": prompt,
            "completion": completion,
            "cached": cached,
            "batched": batched,
        },
    )
    assert row is not None
    py = pricing.estimate_cost_usd(LOCAL, prompt, completion, cached_tokens=cached, batched=batched)
    assert py is not None and Decimal(row["cost"]) == py


def test_an_administrator_sets_lists_and_changes_a_price(client, admin_headers, user_headers):
    path = f"/v1/admin/model-prices/{LOCAL}"
    body = {"rate_in_per_mtok": 0.2, "rate_out_per_mtok": 0.8, "note": "our GPU box"}
    assert client.put(path, json=body, headers=user_headers).status_code == 403
    set_ = client.put(path, json=body, headers=admin_headers)
    assert set_.status_code == 200, set_.text
    assert set_.json()["rate_in_per_mtok"] == 0.2 and set_.json()["changes"] == 1
    assert pricing.estimate_cost_usd(LOCAL, 1_000_000, 1_000_000) == Decimal("1.0")

    changed = client.put(
        path, json={"rate_in_per_mtok": 0, "rate_out_per_mtok": 0}, headers=admin_headers
    )
    assert changed.json()["rate_out_per_mtok"] == 0 and changed.json()["changes"] == 2
    # The first price is kept, not overwritten.
    assert db.query_one("SELECT count(*) AS n FROM model_prices")["n"] == 2

    negative = client.put(
        path, json={"rate_in_per_mtok": -1, "rate_out_per_mtok": 0}, headers=admin_headers
    )
    assert negative.status_code == 422
    listed_model = client.put(
        "/v1/admin/model-prices/gpt-5-nano",
        json={"rate_in_per_mtok": 0, "rate_out_per_mtok": 0},
        headers=admin_headers,
    )
    assert listed_model.status_code == 409
    assert listed_model.json()["detail"]["code"] == "DATASHEET_PRICED"

    client.put(
        "/v1/admin/model-prices/zz-other",
        json={"rate_in_per_mtok": 1, "rate_out_per_mtok": 1},
        headers=admin_headers,
    )
    first = client.get("/v1/admin/model-prices?first=1", headers=admin_headers).json()
    assert first["total_count"] == 2 and [n["model"] for n in first["nodes"]] == [LOCAL]
    assert first["page_info"]["has_next_page"] is True
    after = first["page_info"]["end_cursor"]
    rest = client.get(f"/v1/admin/model-prices?first=5&after={after}", headers=admin_headers)
    assert [n["model"] for n in rest.json()["nodes"]] == ["zz-other"]


def test_an_infinite_price_is_not_a_price():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ModelPriceBody.model_validate_json('{"rate_in_per_mtok": Infinity, "rate_out_per_mtok": 0}')


def _own_endpoint(model: str) -> int:
    uid = user_id_for_subject("test-user")
    db.execute(
        "UPDATE user_settings SET api_key_enc = %s, ai_provider = 'openai_compatible', "
        "ai_base_url = 'https://llm.example.com/v1', ai_model = %s WHERE user_id = %s",
        (crypto.encrypt("test-key"), model, uid),
    )
    return uid


def test_a_person_on_an_unpriced_model_is_told_which_and_where(client, user_headers):
    _own_endpoint(LOCAL)
    settings = client.get("/v1/user/settings", headers=user_headers).json()
    assert settings["unavailable_code"] == "NO_PRICE"
    assert LOCAL in settings["unavailable_message"]
    refused = client.post("/v1/ai/improve-prompt", json={"prompt": "remote"}, headers=user_headers)
    assert refused.status_code == 402
    assert refused.json()["detail"]["code"] == "NO_PRICE"

    _price(LOCAL, "0", "0")
    settings = client.get("/v1/user/settings", headers=user_headers).json()
    assert settings["unavailable_code"] is None and settings["effective_model"] == LOCAL


def test_the_model_list_offers_an_endpoint_the_models_priced_for_it(client, user_headers):
    _own_endpoint(LOCAL)
    _price(LOCAL, "0.2", "0.8")
    listing = client.get("/v1/models", headers=user_headers).json()
    (compatible,) = [p for p in listing["providers"] if p["provider"] == "openai_compatible"]
    (entry,) = compatible["models"]
    assert entry["model"] == LOCAL and entry["rate_out_per_mtok"] == 0.8


def test_routing_never_runs_a_task_on_a_model_it_knows_only_the_price_of():
    _price(LOCAL, "0", "0")
    shape = TaskShape(
        purpose="test",
        structured=StructuredOutput.JSON_SCHEMA,
        batched=False,
        max_output_tokens=100,
        est_prompt_tokens=100,
        candidates=(LOCAL,),
    )
    with pytest.raises(routing.NoEligibleModel, match="priced by an administrator"):
        routing.resolve(shape)
    with pytest.raises(routing.NoEligibleModel, match="priced by an administrator"):
        routing.resolve(shape, override=LOCAL)


def test_budget_refusal_names_the_model():
    entitlement = entitlements.Entitlement(
        owner_key=False, weekly_token_budget=None, spent_this_week=0, has_byo_key=True, groups=[]
    )
    refusal = entitlements.AIConfigUnavailable("NO_PRICE", entitlement, LOCAL)
    assert LOCAL in refusal.message
