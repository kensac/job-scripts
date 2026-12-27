"""Gemini: a datasheet with announced price changes, and the live chat path.

Every Gemini fact was read off the vendor's pages on 2026-11-28; none was
probed live. These tests keep the facts sourced and the dated prices exact,
and check that the strict-schema chat path sends the declared reasoning
effort, which it used to drop for every provider that takes it.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from openai import LengthFinishReasonError
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion
from pydantic import BaseModel

from api import model_choice
from api.ai import live_calls
from api.model_calls import PaidParseError
from core import batch_capabilities, pricing
from core.fallback import exhaustion_reason
from core.providers import registry
from core.providers.spec import StructuredOutput, Wire

CARBON = "gemini-4-carbon"
NEON = "gemini-4-neon"
FLASH_3_8 = "gemini-3.8-flash"
READ_ON = datetime.date(2026, 11, 28)


def _utc(*args: int) -> datetime.datetime:
    return datetime.datetime(*args, tzinfo=datetime.UTC)


class TestDatasheet:
    def test_the_provider_is_registered_after_deepseek(self):
        assert list(registry.PROVIDERS)[-2:] == ["deepseek", "gemini"]
        assert registry.provider_of(CARBON) == "gemini"
        gemini = registry.PROVIDERS["gemini"]
        assert gemini.base_url == "https://generativelanguage.googleapis.com/v1beta/openai/"
        assert gemini.api_key_env == "GEMINI_API_KEY"
        assert gemini.wire is Wire.OPENAI_CHAT

    def test_the_offered_models_are_the_current_text_models(self):
        names = {m.name for m in registry.PROVIDERS["gemini"].models}
        assert names == {
            "gemini-4-neon",
            "gemini-4-carbon",
            "gemini-4-argon",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        }
        # Shut down or rerouted on 2026-12-01.
        assert registry.model("gemini-2.5-pro") is None
        assert registry.model("gemini-2.5-flash") is None

    def test_every_fact_is_vendor_sourced_on_the_day_it_was_read(self):
        for m in registry.PROVIDERS["gemini"].models:
            sources = [m.rates.source, m.rates.batch_source, m.reasoning.source]
            sources += [change.source for change in m.rates.changes]
            for source in sources:
                assert source is not None and source.vendor and source.url
                assert source.read_on == READ_ON, m.name

    def test_temperature_is_never_offered(self):
        """Gemini 4 and 3.6 onward ignore it and a future release will refuse it."""
        assert registry.PROVIDERS["gemini"].supports_temperature is False
        assert model_choice.validate_params("gemini", {"temperature": 0.2}) is not None

    def test_structured_output_is_an_enforced_schema(self):
        for m in registry.PROVIDERS["gemini"].models:
            assert m.structured_output.mode is StructuredOutput.JSON_SCHEMA

    def test_gemini_4_declares_its_window_and_3x_stays_unverified(self):
        for m in registry.PROVIDERS["gemini"].models:
            if m.name.startswith("gemini-4"):
                assert m.context_tokens == 1_048_576
                assert m.output.max_output_tokens == 65_536
            else:
                assert m.context_tokens is None
                assert m.output.max_output_tokens is None
            assert m.output.default_max_output_tokens == 6000


class TestReasoning:
    def test_thinking_cannot_be_turned_off_on_any_model(self):
        for m in registry.PROVIDERS["gemini"].models:
            assert m.reasoning.param == "reasoning_effort"
            assert "none" in m.reasoning.rejects
            assert (
                model_choice.validate_params("gemini", {"reasoning_effort": "none"}, m.name)
                is not None
            )

    def test_the_default_is_the_applications_cheap_default_and_is_accepted(self):
        for m in registry.PROVIDERS["gemini"].models:
            assert m.reasoning.default == "low"
            assert m.reasoning.default in m.reasoning.accepts

    @pytest.mark.parametrize(
        ("model", "value", "ok"),
        [
            (NEON, "xhigh", True),
            (CARBON, "xhigh", False),
            ("gemini-4-argon", "xhigh", False),
            ("gemini-4-hydrogen", "xhigh", True),
            (FLASH_3_8, "minimal", False),
            ("gemini-3.6-flash", "minimal", True),
            ("gemini-3.5-flash-lite", "minimal", True),
            ("gemini-3.1-flash-lite", "xhigh", False),
        ],
    )
    def test_each_model_takes_its_own_levels(self, model, value, ok):
        error = model_choice.validate_params("gemini", {"reasoning_effort": value}, model)
        assert (error is None) is ok


class TestScheduledPrices:
    def test_carbon_doubles_at_the_announced_date(self):
        before = pricing.estimate_cost_usd(CARBON, 1_000_000, 1_000_000, at=_utc(2026, 11, 30, 23))
        after = pricing.estimate_cost_usd(CARBON, 1_000_000, 1_000_000, at=_utc(2026, 12, 1))
        assert before == Decimal("12.00")
        assert after == Decimal("24.00")

    def test_cached_input_follows_the_schedule_too(self):
        before = pricing.estimate_cost_usd(
            CARBON, 1_000_000, 0, cached_tokens=1_000_000, at=_utc(2026, 11, 1)
        )
        after = pricing.estimate_cost_usd(
            CARBON, 1_000_000, 0, cached_tokens=1_000_000, at=_utc(2026, 12, 2)
        )
        assert (before, after) == (Decimal("0.10"), Decimal("0.20"))

    def test_flash_rises_at_the_new_year(self):
        assert pricing.estimate_cost_usd(
            FLASH_3_8, 1_000_000, 1_000_000, at=_utc(2026, 12, 31, 23, 59)
        ) == Decimal("4.50")
        assert pricing.estimate_cost_usd(
            FLASH_3_8, 1_000_000, 1_000_000, at=_utc(2027, 1, 1)
        ) == Decimal("9.00")

    def test_the_batch_discount_applies_on_both_sides(self):
        for at in (_utc(2026, 11, 1), _utc(2027, 2, 1)):
            sync = pricing.estimate_cost_usd(CARBON, 10_000, 10_000, at=at)
            batched = pricing.estimate_cost_usd(CARBON, 10_000, 10_000, batched=True, at=at)
            assert sync is not None and batched == sync * Decimal("0.5")

    def test_an_unknown_time_bills_the_prices_in_force_now(self, monkeypatch):
        rates = pricing.rates_for(CARBON)
        assert rates is not None
        monkeypatch.setattr(pricing, "_now", lambda: _utc(2026, 12, 5))
        assert pricing.tiers_in_force(rates) == rates.changes[0].tiers
        assert pricing.next_change(rates) is None
        assert pricing.estimate_cost_usd(CARBON, 1_000_000, 1_000_000) == Decimal("24.00")

    def test_the_next_change_is_reported_until_it_takes_effect(self):
        rates = pricing.rates_for(CARBON)
        assert rates is not None
        upcoming = pricing.next_change(rates, _utc(2026, 11, 28))
        assert upcoming is not None
        assert upcoming.effective_from == _utc(2026, 12, 1)
        assert pricing.next_change(rates, _utc(2026, 12, 1)) is None

    def test_a_model_without_a_schedule_is_untouched(self):
        assert pricing.estimate_cost_usd(NEON, 1_000_000, 1_000_000, at=_utc(2030, 1, 1)) == (
            Decimal("18.00")
        )


class TestBatchAndExhaustion:
    def test_every_model_has_a_connected_batch_lane_at_half_price(self):
        for m in registry.PROVIDERS["gemini"].models:
            assert m.rates.batch_rate == Decimal("0.5")
            assert m.batch_supported is True
            assert batch_capabilities.unavailable_reason(m.name) is None

    def test_depleted_prepay_credit_is_exhaustion(self):
        body = (
            '{"error": {"code": 402, "message": "Your Prepay credit balance is depleted.", '
            '"status": "PAYMENT_REQUIRED"}}'
        )
        assert exhaustion_reason("gemini", f"402: {body}") is not None

    @pytest.mark.parametrize(
        "error",
        [
            '429: {"error": {"code": 429, "message": "Resource has been exhausted (e.g. check '
            'quota).", "status": "RESOURCE_EXHAUSTED"}}',
            '400: {"error": {"code": 400, "message": "User location is not supported for the API '
            'use.", "status": "FAILED_PRECONDITION"}}',
        ],
    )
    def test_rate_limits_and_preconditions_are_not_exhaustion(self, error):
        assert exhaustion_reason("gemini", error) is None


class _Reply(BaseModel):
    ok: bool


class _FakeParse:
    def __init__(self):
        self.sent: dict | None = None

    async def parse(self, **kwargs):
        self.sent = kwargs

        class _M:
            parsed = _Reply(ok=True)

        class _C:
            message = _M()

        class _U:
            prompt_tokens, completion_tokens, total_tokens = 100, 40, 140
            prompt_tokens_details = None

            class completion_tokens_details:
                reasoning_tokens = 30

        class _R:
            choices = (_C(),)
            usage = _U()

        return _R()


class _FakeClient:
    def __init__(self, completions):
        self.chat = type("chat", (), {"completions": completions})()


async def _parse(provider: str, model: str, **params) -> tuple[dict, dict]:
    fake = _FakeParse()
    cfg = model_choice.AIConfig(
        provider=provider, api_key="k", key_source="owner", model=model, params=params
    )
    _, usage = await live_calls._parse_chat_completions(
        _FakeClient(fake),  # type: ignore[arg-type]
        cfg,
        "Judge it.",
        "posting",
        _Reply,
        30.0,
    )
    assert fake.sent is not None
    return fake.sent, usage


class TestStrictSchemaChatPath:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("model", [NEON, FLASH_3_8, "grok-4.7", "grok-4.3"])
    async def test_the_declared_default_effort_is_sent(self, model):
        """Dropped, gemini-4-neon would think at the vendor's "high"."""
        sent, _ = await _parse(registry.provider_of(model) or "", model)
        assert sent["reasoning_effort"] == "low"

    @pytest.mark.asyncio
    async def test_a_callers_choice_beats_the_default(self):
        sent, _ = await _parse("gemini", NEON, reasoning_effort="xhigh")
        assert sent["reasoning_effort"] == "xhigh"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "model", ["grok-4.20-0309-reasoning", "grok-4.20-0309-non-reasoning", "grok-build-0.1"]
    )
    async def test_a_model_with_no_published_effort_sends_none(self, model):
        sent, _ = await _parse("xai", model)
        assert "reasoning_effort" not in sent

    @pytest.mark.asyncio
    async def test_an_unknown_compatible_model_sends_none(self):
        sent, _ = await _parse("openai_compatible", "some-local-model")
        assert "reasoning_effort" not in sent

    @pytest.mark.asyncio
    async def test_usage_is_billed_as_reported(self):
        """Reasoning tokens are a subset of completion, never added to it."""
        _, usage = await _parse("gemini", NEON)
        assert usage["prompt_tokens"] == 100
        assert usage["completion_tokens"] == 40
        assert usage["reasoning_tokens"] == 30
        assert usage["total_tokens"] == 140

    @pytest.mark.asyncio
    async def test_a_reply_cut_at_the_output_limit_keeps_its_usage(self):
        """The SDK's .parse() raises on finish_reason "length". The provider
        billed the reply, so its usage has to reach the ledger."""

        class _Truncated:
            async def parse(self, **kwargs):
                raise LengthFinishReasonError(
                    completion=ChatCompletion.model_construct(
                        usage=CompletionUsage(
                            prompt_tokens=100, completion_tokens=40, total_tokens=140
                        )
                    )
                )

        cfg = model_choice.AIConfig(
            provider="gemini", api_key="k", key_source="owner", model=NEON, params={}
        )
        with pytest.raises(PaidParseError) as error:
            await live_calls._parse_chat_completions(
                _FakeClient(_Truncated()),  # type: ignore[arg-type]
                cfg,
                "Judge it.",
                "posting",
                _Reply,
                30.0,
            )
        assert error.value.usage["total_tokens"] == 140
