"""Batch model calls: submit waves, read their progress, collect their results.

The public entry points here route each call to the transport of the vendor
that holds it: OpenAI's file batches (`specs`, `transport`, `collection`),
Anthropic's Message Batches (`anthropic_batches`) and Gemini's Batch API
(`gemini_batches`). Scheduled work submits with `submit_batches` and collects
with `collect_finished_batches` on a later sweep, so no worker waits on a
provider queue; `run_responses_batch` submits and waits, for the experiment
runner.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable, Iterable

lazy from openai import AsyncOpenAI

from core import batch_capabilities, providers, store
from core.batch import anthropic_batches as anthropic
from core.batch import gemini_batches as gemini
from core.batch.collection import _collect_batch
from core.batch.progress import TERMINAL_STATES, BatchProgress, is_terminal, read_batch_progress
from core.batch.specs import (
    BATCH_CHARS_PER_TOKEN,
    BATCH_ENDPOINT,
    BATCH_MAX_REQUESTS,
    BATCH_TOKEN_BUDGET,
    BatchEndpoint,
    BatchResult,
    BatchSpec,
    _build_line,
    _estimate_tokens,
    cached_prompt,
    prompt_cache_key,
    structured_response_spec,
)
from core.batch.transport import (
    BATCH_COMPLETION_WINDOW,
    BATCH_POLL_INTERVAL,
    BatchEventCounts,
    BatchEventHook,
    _emit,
    _submit_chunk,
    _wait_for_batch,
)
from core.fallback import ProviderExhausted, exhaustion_reason

logger = logging.getLogger(__name__)
_batch_client: AsyncOpenAI | None = None


def _client() -> AsyncOpenAI | None:
    global _batch_client
    if _batch_client is None:
        key = os.environ.get("OPENAI_API_KEY")
        if key:
            _batch_client = AsyncOpenAI(api_key=key)
    return _batch_client


# How many batch waves may be in flight at once. Each wave is an independent
# OpenAI batch, and a batch spends nearly all its time queued rather than
# consuming local resources, so this bounds provider-side enqueued work rather
# than anything on our side.
BATCH_WAVE_CONCURRENCY = int(os.environ.get("JOBTRACKER_BATCH_WAVE_CONCURRENCY", "4"))


def holder(batch_id: str) -> str:
    """The vendor that holds a batch, read from its id alone.

    The id, not the model, decides: a model switch after submission must not
    change which vendor's key and protocol collect the batch."""
    if gemini.holds(batch_id):
        return "gemini"
    if anthropic.holds(batch_id):
        return "anthropic"
    return "openai"


def _vendor_window(vendor: str) -> int:
    if vendor == "gemini":
        return gemini.COMPLETION_WINDOW_SECONDS
    window = BATCH_COMPLETION_WINDOW.strip().lower()
    if window.endswith("h"):
        return int(float(window[:-1]) * 3600)
    if window.endswith("d"):
        return int(float(window[:-1]) * 86400)
    if window.endswith("m"):
        return int(float(window[:-1]) * 60)
    raise ValueError(f"unrecognised completion window: {BATCH_COMPLETION_WINDOW!r}")


def completion_window_seconds(batch_id: str | None = None) -> int:
    """Seconds the vendor holding `batch_id` may take before the batch ends.

    A batch still non-terminal past this has breached the vendor's own
    guarantee and is the caller's to give up on. OpenAI's is the window this
    application asks for (BATCH_COMPLETION_WINDOW) and moves with it.
    Anthropic expires a Message Batch at 24 hours, the same span, so it shares
    it. Gemini's target is 24 hours, best effort, and it expires a job only at
    48 (gemini_batches.COMPLETION_WINDOW_SECONDS), so a Gemini batch is never
    given up on at OpenAI's deadline. Without an id, the OpenAI window.
    """
    return _vendor_window(holder(batch_id) if batch_id is not None else "openai")


def completion_windows() -> dict[str, int]:
    """Each vendor's completion window, for a query that bounds every batch by
    the shortest or longest before judging each by its own."""
    return {vendor: _vendor_window(vendor) for vendor in batch_capabilities.TRANSPORTS}


def _chunk_specs(specs: list[BatchSpec], max_output_tokens: int) -> list[list[BatchSpec]]:
    chunks: list[list[BatchSpec]] = []
    current: list[BatchSpec] = []
    running = inputs = 0
    for spec in specs:
        count = len(spec.inputs) if spec.inputs is not None else 1
        if count > BATCH_MAX_REQUESTS:
            raise ValueError("one request exceeds the provider embedding input limit")
        cost = _estimate_tokens(spec, max_output_tokens)
        if current and (
            running + cost > BATCH_TOKEN_BUDGET
            or len(current) >= BATCH_MAX_REQUESTS
            or inputs + count > BATCH_MAX_REQUESTS
        ):
            chunks.append(current)
            current = []
            running = inputs = 0
        current.append(spec)
        running += cost
        inputs += count
    if current:
        chunks.append(current)
    return chunks


async def _run_chunk(
    client: AsyncOpenAI,
    specs: list[BatchSpec],
    model: str,
    reasoning_effort: str,
    max_output_tokens: int,
    on_event: BatchEventHook = None,
) -> dict[str, BatchResult]:
    """One OpenAI wave of run_responses_batch: submit it and wait for its results."""
    results: dict[str, BatchResult] = {
        spec.custom_id: BatchResult(spec.custom_id) for spec in specs
    }
    batch_id = await _submit_chunk(
        client, specs, model, reasoning_effort, max_output_tokens, on_event
    )
    batch = await _wait_for_batch(client, batch_id, on_event)
    return await _collect_batch(client, batch, results)


async def submit_batches(
    specs: list[BatchSpec],
    model: str,
    reasoning_effort: str,
    max_output_tokens: int,
    on_event: BatchEventHook = None,
) -> list[str]:
    """Creates every wave and returns their provider ids WITHOUT waiting.

    Splitting submission from collection is what lets a caller release its
    worker: a batch lives entirely provider-side while it queues, so holding a
    slot to poll it is pure waste. Waves are all created up front for the same
    reason - there is nothing local to ration, so no concurrency limit is
    needed here.

    A wave refused because the account cannot pay stops the submission and
    raises ProviderExhausted with the waves already accepted and the requests
    never sent: every later wave would be refused the same way, and the caller
    may send the rest to another model.
    """
    reason = batch_capabilities.unavailable_reason(model)
    if reason:
        raise ValueError(f"BATCH_UNSUPPORTED: {model}: {reason}")
    vendor = providers.provider_of(model)
    if vendor == "anthropic":
        client, submit = anthropic.client(), anthropic.submit_chunk
    elif vendor == "gemini":
        client, submit = gemini.client(), gemini.submit_chunk
    else:
        client, submit = _client(), _submit_chunk
    if not client or not specs:
        return []
    if len({spec.endpoint for spec in specs}) != 1:
        raise ValueError("a provider submission must contain exactly one endpoint")
    # Fails the whole submission before anything is sent, rather than wave by
    # wave below, which would read as a provider error.
    if vendor == "anthropic":
        for spec in specs:
            anthropic.request_params(spec, model, reasoning_effort, max_output_tokens)
    elif vendor == "gemini":
        for spec in specs:
            gemini.request_body(spec, model, reasoning_effort, max_output_tokens)
    chunks = _chunk_specs(specs, max_output_tokens)
    logger.info(f"Submitting {len(specs)} requests as {len(chunks)} batch(es)")
    ids: list[str] = []
    refusal: Exception | None = None
    for index, chunk in enumerate(chunks, start=1):
        try:
            batch = await submit(
                client,  # type: ignore[arg-type]
                chunk,
                model,
                reasoning_effort,
                max_output_tokens,
                on_event,
            )
        except Exception as exc:
            # A failed submission must not discard the waves already created
            # and paid for; the unsubmitted specs fall to the next sweep.
            logger.warning(f"Batch wave {index}/{len(chunks)} submission failed: {exc}")
            reason = exhaustion_reason(vendor, exc)
            if reason is not None:
                assert vendor is not None
                unsent = [spec for later in chunks[index - 1 :] for spec in later]
                raise ProviderExhausted(vendor, reason, ids, unsent) from exc
            refusal = exc
            continue
        ids.append(batch)
    if not ids and refusal is not None:
        # Nothing to keep, so the task fails; the provider's reason is the
        # task's error. On 2026-10-31 it was a billing hard limit, for 374
        # filter chunks over four hours, and only a log line said so.
        raise RuntimeError(f"no batches were accepted by the provider: {refusal}") from refusal
    return ids


def _by_holder(batch_ids: Iterable[str]) -> dict[str, list[str]]:
    """Batch ids grouped by the vendor that holds each (holder), in order."""
    grouped: dict[str, list[str]] = {}
    for batch_id in batch_ids:
        grouped.setdefault(holder(batch_id), []).append(batch_id)
    return grouped


async def _vendor_progress[Retrieved](
    batch_ids: list[str],
    retrieve: Callable[[str], Awaitable[Retrieved]],
    read: Callable[[Retrieved], BatchProgress],
) -> dict[str, BatchProgress]:
    """Status and counts per batch id from one vendor; an unreadable batch is left out."""
    progress: dict[str, BatchProgress] = {}
    for batch_id in batch_ids:
        try:
            progress[batch_id] = read(await retrieve(batch_id))
        except Exception as exc:
            logger.warning(f"Batch {batch_id} status check failed: {exc}")
    return progress


async def batch_progress(batch_ids: list[str]) -> dict[str, BatchProgress]:
    """Provider status and counts per batch id, each asked of the vendor holding
    it. A batch whose vendor has no key here, or whose status cannot be read, is
    left out."""
    held = _by_holder(batch_ids)
    progress: dict[str, BatchProgress] = {}
    openai_ids = held.get("openai", [])
    openai_client = _client() if openai_ids else None
    if openai_client:
        progress.update(await read_batch_progress(openai_client, openai_ids))
    anthropic_ids = held.get("anthropic", [])
    anthropic_client = anthropic.client() if anthropic_ids else None
    if anthropic_client is not None:
        progress.update(
            await _vendor_progress(
                anthropic_ids, anthropic_client.messages.batches.retrieve, anthropic.progress
            )
        )
    gemini_ids = held.get("gemini", [])
    gemini_client = gemini.client() if gemini_ids else None
    if gemini_client is not None:
        progress.update(await _vendor_progress(gemini_ids, gemini_client.get, gemini.progress))
    return progress


async def run_responses_batch(
    specs: list[BatchSpec],
    model: str,
    reasoning_effort: str,
    max_output_tokens: int,
    on_event: BatchEventHook = None,
) -> dict[str, BatchResult]:
    """Submit every request and wait for all of them, for the experiment runner.

    A wave that fails leaves its requests unanswered rather than failing the
    waves beside it."""
    reason = batch_capabilities.unavailable_reason(model)
    if reason:
        raise ValueError(f"BATCH_UNSUPPORTED: {model}: {reason}")
    if providers.provider_of(model) in ("anthropic", "gemini"):
        return await _run_submitted(specs, model, reasoning_effort, max_output_tokens, on_event)
    client = _client()
    if not client:
        return {spec.custom_id: BatchResult(spec.custom_id, error="no api key") for spec in specs}
    if not specs:
        return {}

    chunks = _chunk_specs(specs, max_output_tokens)
    logger.info(
        f"Running {len(specs)} batch requests in {len(chunks)} wave(s) "
        f"(<= {BATCH_TOKEN_BUDGET:,} tokens each)"
    )

    # Waves run concurrently, bounded. Each is an independent OpenAI batch that
    # spends most of its life waiting, so running them in series makes total
    # time the SUM of every wave's queue time: a 37-wave backfill at ~42 min a
    # wave is ~26 hours of mostly idle waiting, holding a worker slot throughout.
    sem = asyncio.Semaphore(max(1, BATCH_WAVE_CONCURRENCY))

    async def run_wave(index: int, chunk: list[BatchSpec]) -> dict[str, BatchResult]:
        async with sem:
            logger.info(f"Batch wave {index}/{len(chunks)}: {len(chunk)} requests")
            return await _run_chunk(
                client, chunk, model, reasoning_effort, max_output_tokens, on_event
            )

    waves = await asyncio.gather(
        *(run_wave(i, c) for i, c in enumerate(chunks, start=1)),
        return_exceptions=True,
    )

    results: dict[str, BatchResult] = {}
    for index, wave in enumerate(waves, start=1):
        if isinstance(wave, BaseException):
            # One wave failing must not discard the ones that succeeded and
            # were already paid for. The unanswered specs simply get no
            # verdict, which the next sweep picks up.
            logger.warning(f"Batch wave {index}/{len(chunks)} failed: {wave}")
            continue
        results.update(wave)
    return results


async def _run_submitted(
    specs: list[BatchSpec],
    model: str,
    reasoning_effort: str,
    max_output_tokens: int,
    on_event: BatchEventHook = None,
) -> dict[str, BatchResult]:
    """Submit-and-wait on the Anthropic or Gemini transport, for the experiment runner."""
    vendor = providers.provider_of(model)
    collect = _collect_anthropic if vendor == "anthropic" else _collect_gemini
    if not (anthropic.client() if vendor == "anthropic" else gemini.client()):
        return {spec.custom_id: BatchResult(spec.custom_id, error="no api key") for spec in specs}
    try:
        ids = await submit_batches(specs, model, reasoning_effort, max_output_tokens, on_event)
    except ProviderExhausted as exc:
        if not exc.accepted:
            raise
        ids = exc.accepted
    custom_ids = [spec.custom_id for spec in specs]
    results: dict[str, BatchResult] = {}
    while ids:
        collected, ids = await collect(ids, on_event, custom_ids)
        results.update({r.custom_id: r for r in collected})
        if ids:
            await asyncio.sleep(BATCH_POLL_INTERVAL)
    for spec in specs:
        results.setdefault(spec.custom_id, BatchResult(spec.custom_id, error="not submitted"))
    return results


async def collect_finished_batches(
    batch_ids: list[str], on_event: BatchEventHook = None
) -> tuple[list[BatchResult], list[str]]:
    """Collect the batches that have reached a terminal state and report the
    ones that have not, without waiting on any of them.

    Waiting each id out in turn meant one straggler held a worker
    and every finished batch beside it: on 2026-09-04 fourteen filter chunks
    sat 14 hours on batches at 207 of 211 and 76 of 81 requests, with ~2,900
    already-paid verdicts uncollectable behind them. A provider batch yields
    nothing until it is terminal, so the unit of partial collection is the
    batch, not the request: take what finished, hand the rest back to be
    parked on again.
    """
    held = _by_holder(batch_ids)
    results: list[BatchResult] = []
    unfinished: list[str] = []
    for vendor, collect in (
        ("anthropic", _collect_anthropic),
        ("gemini", _collect_gemini),
        ("openai", _collect_openai),
    ):
        if held.get(vendor):
            done, waiting = await collect(held[vendor], on_event)
            results.extend(done)
            unfinished.extend(waiting)
    return results, unfinished


async def _collect_openai(
    batch_ids: list[str], on_event: BatchEventHook
) -> tuple[list[BatchResult], list[str]]:
    """OpenAI results name a request by its custom_id, or by the digest it was
    sent under (specs.wire_id), which _collect_batch maps back."""
    client = _client()
    if not client:
        return [], list(batch_ids)
    results: list[BatchResult] = []
    unfinished: list[str] = []
    for batch_id in batch_ids:
        try:
            batch = await client.batches.retrieve(batch_id)
        except Exception as exc:
            # Unreadable is unfinished: a transient provider error delays the
            # collection of this batch rather than dropping it.
            logger.warning(f"Batch {batch_id} status check failed: {exc}")
            unfinished.append(batch_id)
            continue
        _emit(on_event, batch)
        if batch.status not in TERMINAL_STATES:
            unfinished.append(batch_id)
            continue
        collected: dict[str, BatchResult] = {}
        await _collect_batch(client, batch, collected, create_missing=True)
        results.extend(collected.values())
    return results, unfinished


async def _collect_anthropic(
    batch_ids: list[str], on_event: BatchEventHook, custom_ids: Iterable[str] | None = None
) -> tuple[list[BatchResult], list[str]]:
    """Anthropic results name a request by the id it was sent under
    (anthropic.wire_id). `custom_ids` maps them back; without it they are the
    submitting task's frozen requests."""
    claude = anthropic.client()
    if not claude:
        return [], list(batch_ids)
    given = None if custom_ids is None else anthropic.wire_ids(custom_ids)
    results: list[BatchResult] = []
    unfinished: list[str] = []
    for batch_id in batch_ids:
        try:
            batch = await claude.messages.batches.retrieve(batch_id)
            anthropic.emit(on_event, batch)
            if batch.processing_status != "ended":
                unfinished.append(batch_id)
                continue
            known = given
            if known is None:
                known = anthropic.wire_ids(store.submitted_custom_ids(batch_id))
            collected: dict[str, BatchResult] = {}
            await anthropic.collect(claude, batch, collected, known, create_missing=True)
        except Exception as exc:
            # Unreadable is unfinished, as for the OpenAI batches.
            logger.warning(f"Batch {batch_id} collection failed: {exc}")
            unfinished.append(batch_id)
            continue
        results.extend(collected.values())
    return results, unfinished


async def _collect_gemini(
    batch_ids: list[str], on_event: BatchEventHook, custom_ids: Iterable[str] | None = None
) -> tuple[list[BatchResult], list[str]]:
    """Gemini results name a request by the key it was sent under
    (gemini_batches.wire_ids). `custom_ids` maps them back; without it they are
    the submitting task's frozen requests."""
    gem = gemini.client()
    if not gem:
        return [], list(batch_ids)
    given = None if custom_ids is None else gemini.wire_ids(custom_ids)
    results: list[BatchResult] = []
    unfinished: list[str] = []
    for batch_id in batch_ids:
        try:
            job = await gem.get(batch_id)
            gemini.emit(on_event, job)
            if not is_terminal(gemini.progress(job).status):
                unfinished.append(batch_id)
                continue
            known = given
            if known is None:
                known = gemini.wire_ids(store.submitted_custom_ids(batch_id))
            collected: dict[str, BatchResult] = {}
            await gemini.collect(gem, job, collected, known, create_missing=True)
        except Exception as exc:
            # Unreadable is unfinished, as for the OpenAI batches.
            logger.warning(f"Batch {batch_id} collection failed: {exc}")
            unfinished.append(batch_id)
            continue
        results.extend(collected.values())
    return results, unfinished


__all__ = [
    "BATCH_CHARS_PER_TOKEN",
    "BATCH_COMPLETION_WINDOW",
    "BATCH_ENDPOINT",
    "BATCH_MAX_REQUESTS",
    "BATCH_POLL_INTERVAL",
    "BATCH_TOKEN_BUDGET",
    "BATCH_WAVE_CONCURRENCY",
    "BatchEndpoint",
    "BatchEventCounts",
    "BatchEventHook",
    "BatchProgress",
    "BatchResult",
    "BatchSpec",
    "_build_line",
    "_chunk_specs",
    "_client",
    "_collect_batch",
    "_emit",
    "_estimate_tokens",
    "_submit_chunk",
    "_wait_for_batch",
    "batch_progress",
    "cached_prompt",
    "collect_finished_batches",
    "completion_window_seconds",
    "completion_windows",
    "holder",
    "is_terminal",
    "prompt_cache_key",
    "run_responses_batch",
    "structured_response_spec",
    "submit_batches",
]
