"""Google Gemini, as a datasheet.

Live calls go through Google's OpenAI-compatible Chat Completions endpoint,
so the chat wire needs only a base_url. Batches cannot: the compatible batch
endpoint takes no file upload or download, so core.batch.gemini_batches speaks
the native Batch API instead.

Every fact here was read off the vendor's pages on 2026-11-28; nothing was
probed live, because no key was available.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from core.providers.spec import (
    Model,
    Output,
    Provider,
    RateChange,
    Rates,
    Reasoning,
    Source,
    StructuredOutput,
    StructuredOutputSpec,
    Tier,
    Wire,
)

_READ_ON = datetime.date(2026, 11, 28)

_PRICING = Source(
    url="https://ai.google.dev/gemini-api/docs/pricing",
    read_on=_READ_ON,
    vendor=True,
    note=(
        "redirects to aistudio.google.com/docs/pricing; paid tier, one tier per model "
        "(no prompt-length split); output prices include thinking tokens"
    ),
)

_MODELS = Source(
    url="https://ai.google.dev/gemini-api/docs/models",
    read_on=_READ_ON,
    vendor=True,
    note=(
        "Gemini 4 context 1,048,576 tokens shared by input, thinking and output; "
        "default synchronous output cap 65,536; 3.x limits not stated on the pages read; "
        "gemini-3.1-flash-lite shuts down 2027-05-07"
    ),
)

_THINKING = Source(
    url="https://ai.google.dev/gemini-api/docs/thinking",
    read_on=_READ_ON,
    vendor=True,
    note="per-model thinking levels; Gemini 3 and 4 cannot turn thinking off",
)

_COMPAT = Source(
    url="https://ai.google.dev/gemini-api/docs/openai",
    read_on=_READ_ON,
    vendor=True,
    note=(
        "reasoning_effort maps to the thinking level; beta.chat.completions.parse with a "
        "Pydantic response_format is the documented structured-output call"
    ),
)

_BATCH = Source(
    url="https://ai.google.dev/gemini-api/docs/batch-api",
    read_on=_READ_ON,
    vendor=True,
    note=(
        "native Batch API at 50% of standard prices; jobs pending or running past 48 hours "
        "expire; target turnaround 24 hours, best effort"
    ),
)

_CACHING = Source(
    url="https://ai.google.dev/gemini-api/docs/caching",
    read_on=_READ_ON,
    vendor=True,
    note="implicit caching on Gemini 4 only, with no write charge; reads bill at the cached rate",
)

# The pricing page gives each announced increase as a date with no time or
# zone; it is taken as 00:00 UTC, so a call made on that date bills at the
# new price. Unverified against an invoice.
_CARBON_INCREASE = datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC)
_FLASH_INCREASE = datetime.datetime(2027, 1, 1, tzinfo=datetime.UTC)


def _tier(rate_in: str, rate_out: str, cached: str) -> tuple[Tier, ...]:
    # rate_cache_write_in stays None: implicit caching charges no write, and
    # this application creates no explicit cache, so a receipt never reports one.
    return (Tier(None, Decimal(rate_in), Decimal(rate_out), Decimal(cached)),)


def _rates(
    rate_in: str,
    rate_out: str,
    cached: str,
    *,
    then: tuple[datetime.datetime, str, str, str] | None = None,
) -> Rates:
    changes = ()
    if then is not None:
        effective_from, later_in, later_out, later_cached = then
        changes = (RateChange(effective_from, _tier(later_in, later_out, later_cached), _PRICING),)
    return Rates(
        tiers=_tier(rate_in, rate_out, cached),
        batch_rate=Decimal("0.5"),
        source=_PRICING,
        batch_source=_BATCH,
        changes=changes,
    )


# Gemini 3 and 4 always think, so "none" is refused on every model. Each model
# also refuses whichever of "minimal" and "xhigh" the thinking page does not
# list for it. The default is "low", the application's cheap default on every
# other datasheet, not the vendor's own (gemini-4-neon defaults to "high"); it
# is accepted by every model below.
_LEVELS = ("minimal", "low", "medium", "high", "xhigh")


def _reasoning(*accepts: str) -> Reasoning:
    rejects = ("none", *(level for level in _LEVELS if level not in accepts))
    return Reasoning(
        param="reasoning_effort",
        accepts=accepts,
        rejects=rejects,
        default="low",
        source=_THINKING,
    )


# 6,000 is the default cap every chat-wire datasheet sends, which holds a
# low-effort reasoning pass and the JSON answer (core.fallback's filter cap is
# the same number). Thinking tokens count against the cap.
_DEFAULT_OUTPUT = 6000

# The compatible endpoint reports OpenAI finish reasons, "length" at the cap.
# Read off the compatibility page, not observed.
_OUTPUT_4 = Output(
    max_output_tokens=65_536,
    default_max_output_tokens=_DEFAULT_OUTPUT,
    truncation_finish_reason="length",
    truncates_silently=False,
)
# None: the 3.x pages read do not state a cap, so routing does not refuse a
# task on one and the vendor answers for it.
_OUTPUT_3 = Output(
    max_output_tokens=None,
    default_max_output_tokens=_DEFAULT_OUTPUT,
    truncation_finish_reason="length",
    truncates_silently=False,
)

# Gemini 4: input, thinking and output share one window (_MODELS).
_CONTEXT_4 = 1_048_576

# Strict json_schema through .parse(), per the compatibility page. Gemini drops
# the keywords it does not support (minLength, maxLength and the like) rather
# than refusing the schema, so a length bound in a response model is not
# enforced here; the parsed object is still validated locally by Pydantic.
_SCHEMA = StructuredOutputSpec(mode=StructuredOutput.JSON_SCHEMA)


def _model(
    name: str,
    note: str,
    rates: Rates,
    reasoning: Reasoning,
    *,
    gemini_4: bool,
) -> Model:
    return Model(
        name=name,
        note=note,
        context_tokens=_CONTEXT_4 if gemini_4 else None,
        structured_output=_SCHEMA,
        rates=rates,
        reasoning=reasoning,
        output=_OUTPUT_4 if gemini_4 else _OUTPUT_3,
        supports_explicit_prompt_cache=False,
        batch_supported=True,
    )


PROVIDER = Provider(
    name="gemini",
    wire=Wire.OPENAI_CHAT,
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key_env="GEMINI_API_KEY",
    # Gemini 4 and 3.6 onward ignore temperature, and the vendor docs (read
    # 2026-11-28) say a future release will refuse it with a 400; never sent.
    supports_temperature=False,
    batch_endpoint="models/{model}:batchGenerateContent",
    # https://ai.google.dev/gemini-api/docs/api-errors (read 2026-11-28): prepaid
    # credit running out is HTTP 402 payment_required, "Your Prepay credit
    # balance is depleted.", not to be retried. Disabled billing is one example
    # of a 400 failed_precondition, a code that covers any unmet prerequisite,
    # so it is not a marker. 429 (rate_limit_exceeded, quota_exceeded,
    # RESOURCE_EXHAUSTED) is a limit that clears on its own and must never move
    # work to another provider.
    exhaustion_markers=("prepay credit balance is depleted", "payment_required"),
    source=_COMPAT,
    models=(
        _model(
            "gemini-3.5-flash-lite",
            "Cheapest current Gemini; batch 50% off",
            _rates("0.30", "2.50", "0.03"),
            _reasoning("minimal", "low", "medium", "high"),
            gemini_4=False,
        ),
        _model(
            "gemini-3.1-flash-lite",
            "Older Flash-Lite; shuts down 2027-05-07",
            _rates("0.25", "1.50", "0.025"),
            _reasoning("minimal", "low", "medium", "high"),
            gemini_4=False,
        ),
        _model(
            "gemini-3.6-flash",
            "Gemini 3.6 Flash; price rises 2027-01-01",
            _rates("0.75", "3.75", "0.075", then=(_FLASH_INCREASE, "1.50", "7.50", "0.15")),
            _reasoning("minimal", "low", "medium", "high"),
            gemini_4=False,
        ),
        _model(
            "gemini-3.8-flash",
            "Gemini 3.8 Flash; price rises 2027-01-01",
            _rates("0.75", "3.75", "0.075", then=(_FLASH_INCREASE, "1.50", "7.50", "0.15")),
            _reasoning("low", "medium", "high"),
            gemini_4=False,
        ),
        _model(
            "gemini-4-hydrogen",
            "Gemini 4 Hydrogen; 1M context",
            _rates("1.50", "7.50", "0.075"),
            _reasoning("low", "medium", "high", "xhigh"),
            gemini_4=True,
        ),
        _model(
            "gemini-4-carbon",
            "Gemini 4 Carbon; 1M context, price doubles 2026-12-01",
            _rates("2.00", "10.00", "0.10", then=(_CARBON_INCREASE, "4.00", "20.00", "0.20")),
            _reasoning("low", "medium", "high"),
            gemini_4=True,
        ),
        _model(
            "gemini-4-argon",
            "Gemini 4 Argon; 1M context, price doubles 2026-12-01",
            _rates("2.00", "10.00", "0.10", then=(_CARBON_INCREASE, "4.00", "20.00", "0.20")),
            _reasoning("low", "medium", "high"),
            gemini_4=True,
        ),
        _model(
            "gemini-4-neon",
            "Strongest Gemini; 1M context",
            _rates("3.00", "15.00", "0.15"),
            _reasoning("low", "medium", "high", "xhigh"),
            gemini_4=True,
        ),
    ),
)
