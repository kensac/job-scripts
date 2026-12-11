"""Regression cases from vendor documentation reviewed September 23, 2026."""

from decimal import Decimal

import pytest

from api import model_choice
from api.routers.users_routes.model_catalog import _catalog
from core import pricing
from core.batch import dispatch
from core.batch.specs import BatchSpec
from core.providers import registry


def test_catalog_distinguishes_vendor_batch_from_application_transport():
    anthropic = {m["model"]: m for m in _catalog("anthropic")}
    opus = anthropic["claude-opus-5"]
    assert opus["vendor_batch_supported"] is True
    assert opus["batch_available"] is True
    grok = {m["model"]: m for m in _catalog("xai")}["grok-4.3"]
    assert grok["vendor_batch_supported"] is True
    assert "not implemented" in grok["batch_unavailable_reason"]
    assert opus["cache_write_5m_per_mtok"] == 6.25
    assert opus["cache_write_1h_per_mtok"] == 10
    assert opus["rate_cached_in_per_mtok"] == 0.5


@pytest.mark.asyncio
async def test_unsupported_batch_never_uses_openai_credentials(monkeypatch):
    def wrong_provider_client():
        pytest.fail("a non-OpenAI model reached the OpenAI batch client")

    monkeypatch.setattr(dispatch, "_client", wrong_provider_client)
    with pytest.raises(ValueError, match="BATCH_UNSUPPORTED"):
        await dispatch.submit_batches([BatchSpec("one")], "grok-4.3", "low", 256)


@pytest.mark.parametrize("model", ["gpt-5.6-luna", "gpt-5.6-terra", "gpt-5.6-sol"])
def test_gpt56_long_context_prices_the_full_request(model):
    before = pricing.estimate_cost_usd(model, 272_000, 1_000, cache_write_tokens=0)
    after = pricing.estimate_cost_usd(model, 272_001, 1_000, cache_write_tokens=0)
    assert after > before * Decimal("1.9")


@pytest.mark.parametrize(
    ("name", "input_rate", "output_rate", "cached_rate"),
    [
        ("claude-fable-5-2", "8", "40", "0.20"),
        ("claude-fable-5-1", "10", "50", "0.25"),
        ("claude-opus-5-5", "4", "20", "0.20"),
        ("claude-sonnet-5-5", "2", "10", "0.10"),
        ("claude-haiku-5-5", "0.10", "0.50", "0.01"),
        ("gpt-6.1-terra", "1", "5", "0.05"),
        ("gpt-6.1-sol", "2", "10", "0.10"),
        ("gpt-6.2-sol", "2", "10", "0.10"),
        ("gpt-6.2-astra", "8", "40", "0.40"),
        ("grok-4.7", "2", "6", "0.50"),
        ("grok-build-0.1", "1", "2", "0.20"),
        ("deepseek-flash", "0.30", "1.20", "0.006"),
    ],
)
def test_current_models_have_vendor_verified_prices(name, input_rate, output_rate, cached_rate):
    model = registry.model(name)
    assert model is not None
    assert model.rates.source.vendor
    assert model.rates.source.read_on is not None
    tier = model.rates.tiers[0]
    assert (tier.rate_in, tier.rate_out, tier.rate_cached_in) == tuple(
        map(Decimal, (input_rate, output_rate, cached_rate))
    )


def test_haiku_55_long_prompts_bill_the_whole_request_at_five_times():
    """Read 2026-10-30: the second tier starts past 100K prompt tokens."""
    at = pricing.estimate_cost_usd("claude-haiku-5-5", 100_000, 1_000, cache_write_tokens=0)
    past = pricing.estimate_cost_usd("claude-haiku-5-5", 100_001, 1_000, cache_write_tokens=0)
    assert past > at * Decimal("4.9")


def test_haiku_does_not_accept_an_effort_control():
    assert model_choice.validate_params("anthropic", {"effort": "high"}, "claude-haiku-4-5")


def test_grok_discount_is_model_specific():
    assert registry.model("grok-4.3").rates.batch_rate == Decimal("0.8")
    assert registry.model("grok-4.7").rates.batch_rate == Decimal("0.8")
    assert registry.model("grok-build-0.1").rates.batch_rate is None


def test_retired_grok_build_stays_priced_but_off_the_picker():
    model = registry.model("grok-build-0.1")
    assert model is not None and not model.selectable


@pytest.mark.parametrize("model", ["gpt-6.1-terra", "gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra"])
def test_gpt61_and_62_cache_reads_bill_at_five_percent(model):
    """Read 2026-11-28: these four cache-read at 0.05x input, GPT-6 at 0.1x."""
    for tier in registry.model(model).rates.tiers:
        assert tier.rate_cached_in == tier.rate_in * Decimal("0.05")
        assert tier.rate_cache_write_in == tier.rate_in * Decimal("1.25")


def test_grok_long_context_starts_at_200k():
    before = pricing.estimate_cost_usd("grok-4.6", 199_999, 1_000)
    at = pricing.estimate_cost_usd("grok-4.6", 200_000, 1_000)
    assert at > before * Decimal("1.9")
