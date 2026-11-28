"""Direct Claude API rates and capabilities, reviewed 2026-09-23; 5.5 models 2026-10-30;
Fable 5.2 2026-11-28."""

from __future__ import annotations

import datetime
from dataclasses import replace
from decimal import Decimal

from core.providers.spec import (
    Model,
    Output,
    Provider,
    Rates,
    Reasoning,
    Source,
    StructuredOutput,
    StructuredOutputSpec,
    Tier,
    Wire,
)

_PRICES = Source(
    url="https://platform.claude.com/docs/en/about-claude/pricing",
    read_on=datetime.date(2026, 9, 23),
    vendor=True,
    note="Direct global API prices; cache and batch discounts stack",
)

_BATCH = Source(
    url="https://platform.claude.com/docs/en/build-with-claude/batch-processing",
    read_on=datetime.date(2026, 9, 23),
    vendor=True,
    note="Message Batches at 50%; requires a separate collector",
)

# Haiku has no effort control. The other listed current models support these
# levels; preserving an unset default avoids changing existing request intent.
_EFFORT = Reasoning(
    param="effort",
    accepts=("low", "medium", "high", "xhigh", "max"),
    rejects=(),
    default=None,
    source=Source(
        url="https://platform.claude.com/docs/en/build-with-claude/effort",
        read_on=datetime.date(2026, 9, 23),
        vendor=True,
    ),
)

_OUTPUT = Output(
    max_output_tokens=128_000,
    default_max_output_tokens=4000,
    truncation_finish_reason="max_tokens",
    truncates_silently=False,
)

# The Messages API takes a Pydantic model as output_format and enforces it.
_SCHEMA = StructuredOutputSpec(mode=StructuredOutput.JSON_SCHEMA)


_PRICES_1030 = replace(_PRICES, read_on=datetime.date(2026, 10, 30))
_PRICES_1128 = replace(_PRICES, read_on=datetime.date(2026, 11, 28))

# A tier's cache-write rate is the ONE-HOUR rate, 2x input, because the only
# writes this application requests are core.batch's one-hour breakpoints; a
# live call sends no cache_control and writes nothing. Should five-minute
# writes appear they are billed at the hour's rate, which overstates.
_WRITE_1H = Decimal("2")


def _rates(rate_in: str, rate_out: str, rate_cached_in: str, source: Source = _PRICES) -> Rates:
    return Rates(
        tiers=(
            Tier(
                None,
                Decimal(rate_in),
                Decimal(rate_out),
                Decimal(rate_cached_in),
                Decimal(rate_in) * _WRITE_1H,
            ),
        ),
        batch_rate=Decimal("0.5"),
        source=source,
        batch_source=_BATCH,
    )


_MODELS = Source(
    "https://platform.claude.com/docs/en/models/overview",
    datetime.date(2026, 9, 23),
    True,
)
_HAIKU_EFFORT = Reasoning(None, (), (), None, _MODELS)
_HAIKU_OUTPUT = Output(64_000, 4000, "max_tokens", False)
_API_MODELS = Source(
    "https://api.anthropic.com/v1/models",
    datetime.date(2026, 9, 23),
    True,
    "Read-only model catalog: limits, effort levels and structured-output support",
)
_EFFORT_46 = Reasoning("effort", ("low", "medium", "high", "max"), ("xhigh",), None, _API_MODELS)
_EFFORT_45 = Reasoning("effort", ("low", "medium", "high"), ("xhigh", "max"), None, _API_MODELS)


def _current(
    name: str, note: str, rate_in: str, rate_out: str, cached: str, source: Source = _PRICES
) -> Model:
    return Model(
        name=name,
        note=note,
        context_tokens=1_000_000,
        structured_output=_SCHEMA,
        rates=_rates(rate_in, rate_out, cached, source),
        reasoning=_EFFORT,
        output=_OUTPUT,
        batch_supported=True,
        cache_write_5m_per_mtok=Decimal(rate_in) * Decimal("1.25"),
        cache_write_1h_per_mtok=Decimal(rate_in) * Decimal("2"),
    )


PROVIDER = Provider(
    name="anthropic",
    wire=Wire.ANTHROPIC_MESSAGES,
    base_url=None,
    api_key_env="ANTHROPIC_API_KEY",
    supports_temperature=False,
    batch_endpoint="/v1/messages/batches",
    # A 400 invalid_request_error reading "Your credit balance is too low to
    # access the Anthropic API", and the SDK's billing_error error type
    # (anthropic.types.shared.BillingError). The SDK's exception text carries
    # the whole body, so the type is in it.
    exhaustion_markers=("credit balance is too low", "billing_error"),
    source=_MODELS,
    models=(
        Model(
            name="claude-opus-5",
            note="Previous Opus generation; existing default preserved",
            context_tokens=1_000_000,
            structured_output=_SCHEMA,
            rates=_rates("5.00", "25.00", "0.500"),
            reasoning=_EFFORT,
            output=_OUTPUT,
            batch_supported=True,
            cache_write_5m_per_mtok=Decimal("6.25"),
            cache_write_1h_per_mtok=Decimal("10"),
        ),
        Model(
            name="claude-sonnet-5",
            # Sonnet 5's launch intro price ($2/$10) became the standard price.
            note="Strong quality at lower cost",
            context_tokens=1_000_000,
            structured_output=_SCHEMA,
            rates=_rates("2.00", "10.00", "0.200"),
            reasoning=_EFFORT,
            output=_OUTPUT,
            batch_supported=True,
            cache_write_5m_per_mtok=Decimal("2.5"),
            cache_write_1h_per_mtok=Decimal("4"),
        ),
        Model(
            name="claude-haiku-4-5",
            note="Fast and cheap for simple filters",
            context_tokens=200_000,
            structured_output=_SCHEMA,
            rates=_rates("1.00", "5.00", "0.100"),
            reasoning=_HAIKU_EFFORT,
            output=_HAIKU_OUTPUT,
            batch_supported=True,
            cache_write_5m_per_mtok=Decimal("1.25"),
            cache_write_1h_per_mtok=Decimal("2"),
        ),
        _current("claude-opus-5-5", "Current Opus; adaptive thinking always on", "4", "20", "0.2"),
        _current("claude-sonnet-5-5", "Current Sonnet", "2", "10", "0.1", _PRICES_1030),
        Model(
            name="claude-haiku-5-5",
            note="Current Haiku; batched, priced like gpt-6-luna",
            context_tokens=1_000_000,
            structured_output=_SCHEMA,
            # A request whose prompt passes 100K tokens bills every token in
            # it at the second tier, cache reads and writes included.
            rates=Rates(
                tiers=(
                    Tier(
                        100_000, Decimal("0.10"), Decimal("0.50"), Decimal("0.01"), Decimal("0.20")
                    ),
                    Tier(None, Decimal("0.50"), Decimal("2.50"), Decimal("0.05"), Decimal("1.00")),
                ),
                batch_rate=Decimal("0.5"),
                source=_PRICES_1030,
                batch_source=_BATCH,
            ),
            reasoning=_EFFORT,
            output=_OUTPUT,
            batch_supported=True,
            cache_write_5m_per_mtok=Decimal("0.125"),
            cache_write_1h_per_mtok=Decimal("0.20"),
        ),
        _current(
            "claude-fable-5-2",
            "Current Fable; adaptive thinking always on",
            "8",
            "40",
            "0.20",
            _PRICES_1128,
        ),
        _current(
            "claude-fable-5-1",
            "Previous Fable generation; adaptive thinking always on",
            "10",
            "50",
            "0.25",
        ),
        _current("claude-fable-5", "Older Fable generation", "10", "50", "1"),
        _current("claude-opus-4-8", "Legacy Opus 4.8; 1M context", "5", "25", "0.5"),
        _current("claude-opus-4-7", "Legacy Opus 4.7; 1M context", "5", "25", "0.5"),
        replace(
            _current("claude-opus-4-6", "Legacy Opus 4.6; 1M context", "5", "25", "0.5"),
            reasoning=_EFFORT_46,
        ),
        replace(
            _current("claude-sonnet-4-6", "Legacy Sonnet 4.6; 1M context", "3", "15", "0.3"),
            reasoning=_EFFORT_46,
        ),
        replace(
            _current("claude-opus-4-5-20251101", "Pinned legacy Opus 4.5", "5", "25", "0.5"),
            context_tokens=200_000,
            output=_HAIKU_OUTPUT,
            reasoning=_EFFORT_45,
        ),
        replace(
            _current(
                "claude-sonnet-4-5-20250929",
                "Pinned legacy Sonnet 4.5; standard 200K context",
                "3",
                "15",
                "0.3",
            ),
            # The model API advertises a 1M beta capacity. This client does
            # not send the long-context beta header, so expose the documented
            # standard limit rather than promise a capability we do not use.
            context_tokens=200_000,
            output=_HAIKU_OUTPUT,
            reasoning=_HAIKU_EFFORT,
        ),
        Model(
            name="claude-haiku-4-5-20251001",
            note="Pinned Haiku 4.5 snapshot; no effort parameter",
            context_tokens=200_000,
            structured_output=_SCHEMA,
            rates=_rates("1", "5", "0.1"),
            reasoning=_HAIKU_EFFORT,
            output=_HAIKU_OUTPUT,
            batch_supported=True,
            cache_write_5m_per_mtok=Decimal("1.25"),
            cache_write_1h_per_mtok=Decimal("2"),
        ),
    ),
)
