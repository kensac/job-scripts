"""Live checks and the verdict rows they write.

run_check is THE single way any worker or API path runs a live AI check and
records its verdict, and Verdict.row the one shape every verdict row takes,
batched or live. Every row carries the full column set (company, title,
model, duration, tokens, context) so audit surfaces never show gaps, and
metrics are incremented in exactly one place (Verdict.count). Do not call
add_ai_result directly from new code paths; route them through here.
record_manual is the same row for a verdict reached without a model call.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel

from api import ai_pause, db, metrics, model_calls, telemetry
from api.ai import live_calls
from api.budget.booking import Booking, book_live
from api.budget.cap import SpendCapReached
from api.model_choice import AIConfig
from core import pricing
from core.providers import registry
from core.verdicts.ledger import add_ai_result, add_ai_results, ai_result_row

T = TypeVar("T", bound=BaseModel)


async def run_check[T: BaseModel](
    cfg: AIConfig,
    *,
    url: str,
    check_type: str,
    instructions: str,
    input_text: str,
    response_model: type[T],
    verdict_of: Callable[[T], tuple[bool, str | None]],
    booking: Booking,
    page_fetch_id: int | None,
    company: str = "",
    job_title: str = "",
    filter_name: str | None = None,
    prompt_hash: str | None = None,
    context: str = "worker",
) -> tuple[T | None, dict[str, int | None]]:
    """Runs one structured check, records a complete verdict row + metrics.

    verdict_of maps the parsed response to (rejected, reason). Failures are
    recorded (status 'failed') and re-raised for the caller's retry policy.

    The call is booked here, to `booking`, in the transaction that writes its
    verdict, so the verdict names it (model_call_id); a caller does not book
    it again. page_fetch_id is the fetch whose text input_text was built from.
    """
    common: dict[str, Any] = dict(
        url=url,
        check_type=check_type,
        model=cfg.model,
        provider=cfg.provider,
        key_source=cfg.key_source,
        reasoning_effort=cfg.params.get("reasoning_effort") or cfg.params.get("effort"),
        filter_name=filter_name,
        prompt_hash=prompt_hash,
        company=company,
        job_title=job_title,
        instructions=instructions,
        page_fetch_id=page_fetch_id,
        context=context,
        # live_calls.parse already emits transport metrics for a live call.
        record_call_metrics=False,
    )

    def record(usage: dict[str, int | None], **outcome: Any) -> None:
        duration_ms = int((time.monotonic() - start) * 1000)
        with db.transaction():
            call_id = book_live(booking, cfg.model, usage, duration_ms)
            record_ai_verdict(Verdict(usage=usage, model_call_id=call_id, **common, **outcome))

    start = time.monotonic()
    try:
        parsed, usage = await live_calls.parse(cfg, instructions, input_text, response_model)
    except ai_pause.AIPaused, SpendCapReached:
        # Refused before any request: nothing was asked, so there is no
        # verdict to record, failed or otherwise.
        raise
    except Exception as exc:
        record(
            exc.usage if isinstance(exc, model_calls.PaidParseError) else {},
            rejected=None,
            reason=f"{check_type} check failed: {str(exc)[:100]}",
            parsed_json=None,
            error=str(exc),
        )
        telemetry.capture(
            "ai_call_failed",
            properties={
                "provider": cfg.provider,
                "model": cfg.model,
                "purpose": check_type,
                "context": context,
                "error_class": type(exc).__name__,
                "error": str(exc)[:500],
                "url": url,
            },
        )
        raise
    rejected, reason = (
        verdict_of(parsed) if parsed is not None else (None, "AI returned no parsed response")
    )
    record(
        usage,
        rejected=rejected,
        reason=reason,
        parsed_json=json.dumps(parsed.model_dump()) if parsed is not None else None,
    )
    return parsed, usage


_ZERO_USAGE = dict.fromkeys(
    (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "cached_tokens",
        "cache_write_tokens",
        "reasoning_tokens",
    ),
    0,
)


@dataclass(frozen=True, kw_only=True)
class Verdict:
    """The shared result shape. A missing decision is a failed attempt.

    Live calls already emit provider metrics inside live_calls.parse; batch callers
    emit them here. Both paths keep consumed tokens on failed attempts.
    """

    url: str
    check_type: str
    rejected: bool | None
    reason: str | None
    parsed_json: str | None
    usage: dict[str, int | None]
    model: str | None
    # None takes the provider that declares `model`. A batch result names only
    # its model, and a fixed default labelled every Anthropic batch verdict's
    # metrics as OpenAI's.
    provider: str | None = None
    key_source: str = "owner"
    company: str = ""
    job_title: str = ""
    instructions: str | None = ""
    filter_name: str | None = None
    prompt_hash: str | None = None
    context: str = "worker"
    batched: bool = False
    batch_id: str | None = None
    reasoning_effort: str | None = None
    error: str | None = None
    record_call_metrics: bool = True
    shared_call: bool = False
    request_sha256: str | None = None
    page_fetch_id: int | None = None
    # A live call's ledger row; a batched verdict finds its own on insert
    # (core.verdicts.ledger).
    model_call_id: int | None = None

    def __post_init__(self) -> None:
        if self.provider is None:
            object.__setattr__(self, "provider", registry.provider_of(self.model) or "unknown")
        if self.shared_call:
            if self.usage:
                raise ValueError("a companion verdict cannot carry its own provider usage")
            # The caller already booked this response on another verdict. Explicit
            # zero allocation is different from an absent provider usage receipt.
            object.__setattr__(self, "usage", dict(_ZERO_USAGE))
            object.__setattr__(self, "record_call_metrics", False)

    @property
    def status(self) -> str:
        """The verdict row's status: failed when no decision was reached."""
        return "failed" if self.rejected is None else "rejected" if self.rejected else "passed"

    def row(self) -> dict[str, Any]:
        """The ai_queries row this verdict writes."""
        return ai_result_row(
            self.url,
            self.status,
            self.reason,
            self.check_type,
            model=self.model,
            filter_name=self.filter_name,
            prompt_hash=self.prompt_hash,
            company=self.company,
            job_title=self.job_title,
            instructions=self.instructions,
            parsed_json=self.parsed_json,
            config_name=self.context,
            batch_id=self.batch_id,
            reasoning_effort=self.reasoning_effort,
            error=self.error,
            request_sha256=self.request_sha256,
            page_fetch_id=self.page_fetch_id,
            model_call_id=self.model_call_id,
        )

    def count(self) -> None:
        """Process metrics, which a rolled-back transaction cannot take back."""
        metrics.CHECKS.labels(self.check_type, self.status).inc()
        if not self.record_call_metrics:
            return
        usage = self.usage
        metrics.AI_CALLS.labels(
            self.provider, self.model or "unknown", "error" if self.rejected is None else "ok"
        ).inc()
        if not usage:
            return
        cost = pricing.estimate_cost_usd(
            self.model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            cached_tokens=usage.get("cached_tokens"),
            cache_write_tokens=usage.get("cache_write_tokens"),
            batched=self.batched,
        )
        if cost is not None:
            metrics.AI_COST_USD.labels(self.provider, self.model or "unknown", self.key_source).inc(
                float(cost)
            )


def record_ai_verdict(verdict: Verdict) -> int:
    """Write one verdict row and count it in the process metrics; the row's
    id."""
    with db.transaction():
        (query_id,) = add_ai_results([verdict.row()])
    verdict.count()
    return query_id


def record_ai_verdicts(verdicts: list[Verdict]) -> list[int]:
    """record_ai_verdict for many, in one round trip, without metrics.

    The caller counts each verdict after its own transaction commits.
    """
    return add_ai_results([verdict.row() for verdict in verdicts])


def record_manual(
    *,
    url: str,
    check_type: str,
    rejected: bool,
    reason: str,
    company: str = "",
    job_title: str = "",
    context: str = "worker",
) -> None:
    """Record a verdict decided without an AI call (the board says the
    posting is gone, say): the same complete row shape, the same metrics."""
    status = "rejected" if rejected else "passed"
    add_ai_result(
        url,
        status,
        reason,
        check_type,
        company=company,
        job_title=job_title,
        config_name=context,
    )
    metrics.CHECKS.labels(check_type, status).inc()
