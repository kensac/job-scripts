"""Judging postings against one custom-filter snapshot, for whoever runs it.

A person's filter run (tasks.filtering.personal_runs) and a managed board run
(tasks.managed_boards) both come here: `execute_live` makes one call per
posting, `execute_batch` submits provider batches and, once the task is
resumed, records what they answered. Who pays, the budget, progress and what
happens when a chunk completes are the caller's, passed in as ExecutionHooks.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from api import ai_pause, db, model_calls, model_choice, model_fallback, page_refresh, verdicts
from api.ai import batch_results
from api.ai.batch_results import progress_counts
from api.budget import booking, cap, entitlements
from api.config_keys.boards import MANAGED_BOARD_CACHE_WRITES_ENABLED
from api.model_calls import Payer
from api.verdict_equivalence import answering_models
from core import routing
from core.answers import FilterDecision, FilterResult
from core.batch.specs import structured_response_spec
from core.fallback import (
    FILTER_MAX_OUTPUT_TOKENS,
    FILTER_PURPOSE,
    MANAGED_BOARD_PURPOSE,
    custom_filter_shape,
)
from core.filters import build_custom_decision_instructions, build_custom_input
from core.page_fetches import Page, get_contents
from core.providers import registry
from core.verdicts.ledger import decided_custom_urls
from tasks.runtime import (
    SCRAPE_CONCURRENCY,
    AdaptiveLimiter,
    batch_event_hook,
    batching,
    collect_pending,
    consume_result,
    has_batch_work,
    merge_payload,
    submit_or_collect,
)

logger = logging.getLogger(__name__)


def filter_effort(cfg: model_choice.AIConfig) -> str:
    """One value, sent and recorded. OpenAI settings name it reasoning_effort
    and Anthropic settings name it effort; the batch transport takes either."""
    return str(cfg.params.get("reasoning_effort") or cfg.params.get("effort") or "medium")


def fallback_config(
    cfg: model_choice.AIConfig, purpose: str = FILTER_PURPOSE
) -> model_choice.AIConfig:
    """The owner-credit config this run uses: its own, or the purpose's chain's
    next model in its equivalence group while its model's provider is out of
    credit.

    Chosen before the run selects its jobs, so the decided-postings check asks
    for the model that will answer and the sweep does not re-buy postings a
    fallback already decided.
    """
    # Only while the provider is exhausted: otherwise the run's own model goes
    # on to the transport checks that refuse an unsupported one by name.
    if cfg.key_source != "owner" or cfg.provider not in model_fallback.blocked_providers():
        return cfg
    effort = filter_effort(cfg)
    try:
        choice = model_fallback.route(custom_filter_shape(cfg.model, effort, purpose))
    except routing.NoEligibleModel:
        return cfg
    if choice.fallback_from is None:
        return cfg
    params = {k: v for k, v in cfg.params.items() if k not in ("reasoning_effort", "effort")}
    params.update({k: v for k, v in choice.params.items() if k in ("reasoning_effort", "effort")})
    return replace(
        cfg,
        provider=choice.provider,
        model=choice.model,
        api_key=routing.server_key(choice.provider),
        params=params,
        fallback_from=cfg.model,
    )


@dataclass(frozen=True)
class FilterSnapshot:
    """What a custom filter asks, as the run that judges it was given it."""

    name: str
    prompt: str
    on_ambiguous: str
    prompt_hash: str

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> FilterSnapshot:
        return cls(**{key: value[key] for key in cls.__dataclass_fields__})


@dataclass(frozen=True)
class ExecutionHooks:
    """Effects owned by the caller, never by custom-filter evaluation."""

    verdict_label: str
    key_source: str
    # Who a call made for this run is charged to, and the ledger purpose.
    payer: Payer
    purpose: str
    # Counts a collected batch item's tokens; its call is already in the
    # ledger (the checkpoint wrote it), and a live call is booked by run_check.
    record_usage: Callable[[Mapping[str, int | None], str | None, bool], None]
    budget_exceeded: Callable[[], bool]
    cancelled: Callable[[], bool]
    progress: Callable[[int, int, str], None]
    complete: Callable[[], None]


async def check_filter(
    cfg: model_choice.AIConfig,
    job: dict[str, Any],
    page: Page,
    snapshot: FilterSnapshot,
    hooks: ExecutionHooks,
) -> dict[str, int | None]:
    """Run one check. The caller has already excluded what is decided."""
    _, usage = await verdicts.run_check(
        cfg,
        url=job["url"],
        check_type="custom",
        instructions=build_custom_decision_instructions(snapshot.prompt, snapshot.on_ambiguous),
        input_text=build_custom_input(job["company"], job["title"], page.text),
        response_model=FilterDecision,
        verdict_of=lambda parsed: (parsed.should_filter, None),
        booking=booking.Booking(hooks.payer, hooks.key_source, hooks.purpose),
        page_fetch_id=page.fetch_id,
        company=job["company"],
        job_title=job["title"],
        filter_name=hooks.verdict_label,
        prompt_hash=snapshot.prompt_hash,
        context="filter-run",
    )
    return usage


async def execute_live(
    task_id: int,
    cfg: model_choice.AIConfig,
    snapshot: FilterSnapshot,
    jobs: list[dict[str, Any]],
    hooks: ExecutionHooks,
    decided: set[str] | None = None,
) -> None:
    """Judge each job with one live call, as many at once as the limiter
    allows, skipping the decided ones and any without a page of its own.

    `decided`, when the caller already read it for these jobs and this
    model, is used as read: a caller that froze pages only for the jobs it
    found undecided must skip exactly those it did not freeze."""
    # One read of each for the whole run, before the first paid call. Per job,
    # each cost its own BEGIN, read and COMMIT for every candidate, which a
    # worker far from the database pays at full latency (observability.md).
    # Model scope is load-bearing: changing models invalidates the cache rather
    # than treating another model's verdict as this model's work, unless the
    # two were measured and grouped (api.verdict_equivalence).
    if decided is None:
        decided = decided_custom_urls(
            [job["url"] for job in jobs],
            snapshot.prompt_hash,
            answering_models("custom", cfg.model),
        )
    stored = get_contents(
        [job["url"] for job in jobs if "content" not in job and job["url"] not in decided]
    )
    parked = page_refresh.fetch_parked_urls(
        [
            job["url"]
            for job in jobs
            if "content" not in job and job["url"] not in decided and job["url"] not in stored
        ]
    )
    total = len(jobs)
    done = 0
    limiter = AdaptiveLimiter()
    scrape_sem = asyncio.Semaphore(SCRAPE_CONCURRENCY)

    async def one(job: dict[str, Any]):
        if job["url"] in decided:
            return None
        frozen_content = "content" in job
        page = frozen_page(job) if frozen_content else stored.get(job["url"])
        if not page and not frozen_content and job["url"] not in parked:
            page, _closure = await page_refresh.refresh_page(
                job["url"],
                company=job.get("company") or "",
                job_title=job.get("title") or "",
                context="filter-run",
                scrape_sem=scrape_sem,
            )
        # A page that is not the posting's own (a maintenance notice, a
        # shell) answers nothing about it; the posting waits for its text.
        if not page or not page.own:
            return None
        return await check_filter(cfg, job, page, snapshot, hooks)

    index = 0
    pending: dict[asyncio.Task, dict[str, Any]] = {}
    while index < total or pending:
        while index < total and len(pending) < limiter.limit:
            pending[asyncio.create_task(one(jobs[index]))] = jobs[index]
            index += 1
        finished, _ = await asyncio.wait(pending.keys(), return_when=asyncio.FIRST_COMPLETED)
        for future in finished:
            job = pending.pop(future)
            done += 1
            try:
                future.result()
            except ai_pause.AIPaused, cap.SpendCapReached:
                # A refusal for the whole run, not this posting: every other
                # check would meet it too.
                for other in pending:
                    other.cancel()
                raise
            except Exception as exc:
                text = str(exc).lower()
                limiter.record(error=True, rate_limited="429" in text or "rate limit" in text)
                logger.exception("Filter check failed for %s", job["url"])
                continue
            limiter.record()
            if done % 5 == 0:
                hooks.progress(done, total, snapshot.name)
        if hooks.cancelled():
            for future in pending:
                future.cancel()
            logger.info("Task %s cancelled mid-run", task_id)
            return
        if hooks.budget_exceeded():
            for future in pending:
                future.cancel()
            raise PermissionError(f"{entitlements.BUDGET_EXCEEDED} after {done}/{total} checks")
    hooks.progress(total, total, snapshot.name)
    hooks.complete()


def frozen_page(job: dict[str, Any]) -> Page | None:
    """The page a managed board run froze for a job (content_query_id is the
    fetch), or None when it froze none."""
    if job.get("content_query_id") is None or not job.get("content"):
        return None
    return Page(job["content_query_id"], job["content"])


def result_label(unavailable: int, name: str) -> str:
    """The progress label for a collected chunk, naming the postings left
    without page text for a later cycle."""
    return f"{name}; {unavailable} without content, awaiting a later cycle" if unavailable else name


async def prepare_content(
    task_id: int,
    jobs: list[dict[str, Any]],
    *,
    cancelled: Callable[[], bool],
    refresh_page: Callable[..., Awaitable[tuple[Page | None, Any]]] = page_refresh.refresh_page,
) -> tuple[dict[str, Page], int]:
    """The page of every job that has one stored or can fetch one now, and
    how many are still without. A page that keeps coming back empty is not
    fetched again yet (page_refresh.fetch_parked_urls). The count is kept on the
    task so a resumed chunk reports it."""
    contents = get_contents([job["url"] for job in jobs])
    missing = [job for job in jobs if job["url"] not in contents]
    parked = page_refresh.fetch_parked_urls([job["url"] for job in missing])
    pending = [job for job in missing if job["url"] not in parked]
    semaphore = asyncio.Semaphore(SCRAPE_CONCURRENCY)

    async def fetch(job: dict[str, Any]) -> None:
        async with semaphore:
            if cancelled():
                return
            try:
                page, _closure = await refresh_page(
                    job["url"],
                    company=job.get("company") or "",
                    job_title=job.get("title") or "",
                    context="filter-prepare",
                )
                if page and page.own:
                    contents[job["url"]] = page
            except Exception:
                logger.warning(
                    "filter content preparation failed for %s", job["url"], exc_info=True
                )

    await asyncio.gather(*(fetch(job) for job in pending))
    unavailable = sum(job["url"] not in contents for job in jobs)
    merge_payload(task_id, {"content_unavailable": unavailable})
    return contents, unavailable


async def execute_batch(
    task_id: int,
    cfg: model_choice.AIConfig | None,
    snapshot: FilterSnapshot,
    jobs: list[dict[str, Any]],
    hooks: ExecutionHooks,
    *,
    contents: dict[str, Page],
    unavailable: int,
    purpose: str = "filter",
    max_output_tokens: int = FILTER_MAX_OUTPUT_TOKENS,
    complete_without_submission: bool = False,
    collect: Callable[..., Awaitable[list[Any]]] = collect_pending,
    submit: Callable[..., Awaitable[list[Any]]] = submit_or_collect,
) -> None:
    """Submit the jobs that have a page in `contents` as provider batches and
    park the task, or, when the task resumes holding batch work, record each
    answer that landed. `cfg` is None only on that resume: the batch rows
    already say which model answered."""
    resuming = has_batch_work(task_id)
    cache_policy = None
    if not resuming and purpose == MANAGED_BOARD_PURPOSE and cfg:
        cache_policy = _managed_board_cache_policy(cfg)
    instructions = build_custom_decision_instructions(snapshot.prompt, snapshot.on_ambiguous)
    effort = filter_effort(cfg) if cfg else None
    specs, by_url = [], {}
    for job in jobs:
        if resuming:
            by_url[job["url"]] = job
            continue
        page = contents.pop(job["url"], None)
        if not page:
            continue
        specs.append(
            structured_response_spec(
                job["url"],
                instructions,
                build_custom_input(job["company"], job["title"], page.text),
                FilterDecision,
                context={
                    **({"prompt_cache_policy": cache_policy} if cache_policy else {}),
                    "job": job,
                    "page_fetch_id": page.fetch_id,
                    "filter": snapshot.__dict__,
                    "reasoning_effort": effort,
                },
            )
        )
        by_url[job["url"]] = job
    total = len(jobs)
    if not specs and not resuming:
        hooks.progress(0, total, "no content-ready jobs; waiting for a later cycle")
        if complete_without_submission:
            hooks.complete()
        return
    hooks.progress(
        0,
        total,
        "collecting submitted batches"
        if resuming
        else f"batch of {len(specs)} submitted (half price)",
    )

    hook = batch_event_hook(
        task_id,
        purpose,
        cfg.model if cfg else None,
        payer=hooks.payer,
        fallback_from=cfg.fallback_from if cfg else None,
    )
    if resuming:
        logger.info("Task %s: collecting previously submitted results", task_id)
        results = await collect(task_id, hook)
    else:
        assert cfg is not None and effort is not None
        chained = purpose in (FILTER_PURPOSE, MANAGED_BOARD_PURPOSE)
        results = await submit(
            task_id,
            specs,
            cfg.model,
            effort,
            max_output_tokens,
            hook,
            fallback=(
                custom_filter_shape(cfg.fallback_from or cfg.model, effort, purpose)
                if chained
                else None
            ),
            purpose=purpose,
            payer=hooks.payer,
            routed=cfg.fallback_from,
        )
    for start in range(0, len(results), batching.COLLECT_CHUNK):
        chunk = results[start : start + batching.COLLECT_CHUNK]
        try:
            _collect_chunk(task_id, chunk, snapshot, by_url, hooks)
        except Exception:
            # The chunk rolled back whole. Per result, everything before a
            # poisoned result commits and the poison raises for the task's
            # retry, exactly as collection behaved before it was chunked.
            logger.warning(
                "Task %s: chunk failed, collecting it per result", task_id, exc_info=True
            )
            for result in chunk:
                _collect_one(task_id, result, snapshot, by_url, hooks)
        if start + batching.COLLECT_CHUNK < len(results):
            done_count, total_count = progress_counts(task_id)
            hooks.progress(done_count, total_count, result_label(unavailable, snapshot.name))
    done_count, total_count = progress_counts(task_id)
    hooks.progress(done_count, total_count, result_label(unavailable, snapshot.name))
    hooks.complete()


def _managed_board_cache_policy(cfg: model_choice.AIConfig) -> str | None:
    """The prompt-cache policy for a managed board's batch: "no_cache" when
    cache writes are switched off and the provider would otherwise write one."""
    known = registry.model(cfg.model)
    # The Anthropic transport honours no_cache too (anthropic_batches), so a
    # board that falls back there writes no cache either. Gemini needs no
    # policy: its caching is implicit and charges no write (gemini_batches).
    if (
        known
        and (known.supports_explicit_prompt_cache or cfg.provider == "anthropic")
        and not MANAGED_BOARD_CACHE_WRITES_ENABLED.read()
    ):
        return "no_cache"
    return None


@dataclass
class _Collected:
    """What one pending result writes, decided before anything is written."""

    usage: dict[str, int | None]
    model: str | None
    outcome: str
    verdict: verdicts.Verdict | None = None


def _decide(
    result: Any,
    snapshot: FilterSnapshot,
    by_url: dict[str, dict[str, Any]],
    hooks: ExecutionHooks,
) -> _Collected:
    """What one collected result writes: its verdict when the answer parsed,
    a failed verdict otherwise, and nothing for a request it cannot place."""
    url = result.custom_id
    context = (result.request.context or {}) if result.request else {}
    stored = FilterSnapshot.from_mapping(context.get("filter") or snapshot.__dict__)
    job = context.get("job") or by_url.get(url)
    usage = model_calls.batch_usage(result.usage)
    if job is None:
        return _Collected(usage, result.model, "unknown_request")
    parsed = None
    reason = f"batch: {result.error or 'no output'}"
    if not result.error and result.text:
        try:
            parsed = FilterResult.model_validate_json(result.text)
        except ValueError:
            reason = "batch: unparsable output"
    verdict = verdicts.Verdict(
        url=url,
        check_type="custom",
        rejected=parsed.should_filter if parsed else None,
        reason=parsed.reason if parsed else reason,
        parsed_json=result.text if parsed else None,
        usage=usage,
        model=result.model,
        key_source=hooks.key_source,
        company=job["company"],
        job_title=job["title"],
        instructions=result.request.instructions if result.request else None,
        page_fetch_id=context.get("page_fetch_id"),
        filter_name=hooks.verdict_label,
        prompt_hash=stored.prompt_hash,
        context="filter-batch",
        batched=True,
        batch_id=result.batch_id,
        error=result.error,
        reasoning_effort=context.get("reasoning_effort"),
    )
    return _Collected(usage, result.model, "written" if parsed else "failed", verdict)


def _collect_chunk(
    task_id: int,
    results: list[Any],
    snapshot: FilterSnapshot,
    by_url: dict[str, dict[str, Any]],
    hooks: ExecutionHooks,
) -> None:
    """Write a chunk's verdicts, usage and receipts in one transaction.

    Ordered so that what can fail does so before any hook runs: the hooks'
    process metrics cannot be rolled back, and a failed chunk is collected
    again per result. Each table receives its rows in result order, so ids
    match the per-result form.
    """
    with batch_results.consume_results(task_id, results) as receipts:
        collected = []
        for result, receipt in zip(results, receipts, strict=True):
            if receipt.pending:
                planned = _decide(result, snapshot, by_url, hooks)
                receipt.outcome = planned.outcome
                collected.append(planned)
        written = [p.verdict for p in collected if p.verdict is not None]
        verdicts.record_ai_verdicts(written)
        with db.pipeline():
            for planned in collected:
                hooks.record_usage(planned.usage, planned.model, True)
    for verdict in written:
        verdict.count()


def _collect_one(
    task_id: int,
    result: Any,
    snapshot: FilterSnapshot,
    by_url: dict[str, dict[str, Any]],
    hooks: ExecutionHooks,
) -> None:
    """`_collect_chunk` for one result, in its own transaction."""
    with consume_result(task_id, result) as receipt:
        if not receipt.pending:
            return
        planned = _decide(result, snapshot, by_url, hooks)
        receipt.outcome = planned.outcome
        if planned.verdict:
            verdicts.record_ai_verdict(planned.verdict)
        hooks.record_usage(planned.usage, planned.model, True)
