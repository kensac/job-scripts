"""Provider batches: submitting one, parking the task on it, collecting it,
and recording what it cost.

A batch lives provider-side while it queues, so a worker polling one does no
work. The park in here is what frees the slot, and the batch ids in the task
payload are what lets a resumed run reattach to work already paid for instead
of buying it twice.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from decimal import Decimal
from typing import Any

from api import ai_pause, db, events, model_fallback, task_history
from api.ai import batch_results
from api.ai.batch_results import consume_result as consume_result
from api.ai.batch_results import snapshot_specs as snapshot_specs
from api.budget import cap, reservations
from api.model_calls import FLEET, Payer
from api.task_config import configured_model, configured_shape
from core import routing
from core.batch import dispatch
from core.batch.dispatch import completion_window_seconds
from core.batch.specs import BATCH_CHARS_PER_TOKEN, BatchResult, BatchSpec
from core.batch.transport import BatchEventCounts, BatchEventHook
from core.fallback import OUTPUT_RESERVED, ProviderExhausted, exhaustion_reason
from core.payloads.objects import BundleCache
from core.pricing import estimate_cost_usd
from core.providers import registry
from core.routing import Choice, TaskShape
from tasks.runtime.lifecycle import claim_guard

logger = logging.getLogger(__name__)

# Results per collection transaction, for a consumer that writes a chunk at
# a time (filtering, verify_new). A chunk's round trips do not grow with
# its size (tests/test_batch_collection_chunks.py), so this bounds only what
# one transaction holds: its receipt locks and the request text it sends.
# Measured on a test database, 23,396 results took 852 round trips at 500 per
# chunk (about 18 per chunk with its progress read; 88 s from a worker 103 ms
# from the database) where collecting per result took 230,353 (6.6 h).
COLLECT_CHUNK = 500


def _record_batch_ids(task_id: int, batch_ids: list[str], conn: Any = None) -> None:
    """Appends batch ids to the task payload, skipping any already recorded.

    Both the event hook (as each batch is accepted) and the park (as a safety
    net for a submit that ran without a hook) record the same ids, so this has
    to be idempotent or a two-wave submit parks with [b1, b2, b1, b2] and
    collection downloads every output file twice.
    """
    sql = """
        UPDATE tasks SET payload = jsonb_set(
            COALESCE(payload, '{}'::jsonb), '{batch_ids}',
            COALESCE(payload->'batch_ids', '[]'::jsonb) || COALESCE((
                SELECT jsonb_agg(v)
                FROM jsonb_array_elements(%(ids)s::jsonb) AS v
                WHERE NOT COALESCE(payload->'batch_ids', '[]'::jsonb) ? (v #>> '{}')
            ), '[]'::jsonb))
        WHERE id = %(tid)s
        """
    params = {"ids": db.jsonb(batch_ids), "tid": task_id}
    if conn is not None:
        conn.execute(sql, params)
    else:
        db.execute(sql, params)


class AwaitingBatch(Exception):
    """Raised by a handler that has submitted provider batches and has nothing
    left to do until they finish.

    A batch lives entirely provider-side while it queues, so a worker that sits
    polling one is doing no work and cannot be used for anything else. Raising
    this parks the task and frees the slot; poll_batches resumes it once every
    batch reached a terminal state, or gives up once the provider has breached
    its own completion window.
    """


def park_awaiting_batch(task_id: int, batch_ids: list[str]) -> bool:
    """Records the batches a task is waiting on and releases the worker.

    The ids go in the payload so a resumed run reattaches to work already paid
    for instead of resubmitting.

    Returns False when the task was no longer claimable (cancelled, or reaped
    out from under us). That matters: the batches are already submitted and
    billed, so losing their ids here would orphan paid work with nothing left
    pointing at it. The caller must surface that rather than park silently.

    The ids are recorded before the status flips, and unconditionally - even
    when this worker has lost the claim - because an id that reaches no row is
    paid work nothing points at. Only the park itself is refused.
    """
    owned, owned_params = claim_guard(task_id)
    with db.pool.connection() as conn:
        _record_batch_ids(task_id, batch_ids, conn=conn)
        result = conn.execute(
            task_history.recorded(
                f"""
                UPDATE tasks SET status = 'awaiting_batch', started_at = NULL,
                    last_heartbeat = NULL
                WHERE id = %(tid)s AND status = 'running'{owned}
                RETURNING id, worker, attempts, payload->'batch_ids' AS batch_ids
                """,
                "parked",
                detail=task_history.fields("batch_ids"),
            ),
            {"tid": task_id, **owned_params},
        )
        parked = bool(result.rowcount)
    if parked:
        events.publish_task(task_id)
    return parked


@dataclasses.dataclass(frozen=True)
class BatchProvenance:
    """The model a collected run's batches were submitted on, read from their
    stored rows: None when they disagree or none was recorded."""

    model: str | None


def _batch_metadata(task_id: int, batch_ids: list[str]) -> dict[str, dict]:
    """The stored row of each of the task's batches, by provider batch id."""
    return {
        row["provider_batch_id"]: row
        for row in db.query(
            "SELECT provider_batch_id, model FROM ai_batches "
            "WHERE task_id = %s AND provider_batch_id = ANY(%s)",
            (task_id, batch_ids),
        )
    }


def batch_event_hook(
    task_id: int,
    purpose: str,
    model: str | None,
    *,
    payer: Payer = FLEET,
    fallback_from: str | None = None,
) -> BatchEventHook:
    """Register provider progress and who pays for the batch.

    `fallback_from` is the model routing chose when `model` runs in its place
    because its provider was out of credit; the batch row keeps it.

    The batch row records the payer, so the receipt checkpoint can write each
    item to the call ledger (api.model_calls) with it. Cost is the ledger's,
    one row per request: nothing here totals or prices a batch.
    """

    resumed_ids = set(pending_batch_ids(task_id))
    metadata = _batch_metadata(task_id, list(resumed_ids)) if resumed_ids else {}

    def record_event(batch_id: str, status: str, counts: BatchEventCounts) -> None:
        persisted = metadata.get(batch_id, {})
        event_model = persisted.get("model") if batch_id in resumed_ids else model
        db.execute(
            """
            INSERT INTO ai_batches (provider_batch_id, task_id, purpose, model,
                                    requests, completed, failed_count, status, est_tokens,
                                    payer, payer_id, fallback_from)
            VALUES (%(bid)s, %(tid)s, %(purpose)s, %(model)s,
                    %(requests)s, %(completed)s, %(failed)s, %(status)s, %(est)s,
                    %(payer)s, %(payer_id)s, %(fallback_from)s)
            ON CONFLICT (provider_batch_id) DO UPDATE SET
                -- Deprecated shape: older batch rows have no payer. Use the
                -- submitting task's payer on collection. Remove this branch
                -- after all retained batch rows have a payer and every
                -- submitter writes one.
                payer = COALESCE(ai_batches.payer, EXCLUDED.payer),
                payer_id = CASE WHEN ai_batches.payer IS NULL THEN EXCLUDED.payer_id
                                ELSE ai_batches.payer_id END,
                requests = GREATEST(ai_batches.requests, EXCLUDED.requests),
                completed = EXCLUDED.completed,
                failed_count = EXCLUDED.failed_count,
                status = EXCLUDED.status,
                est_tokens = GREATEST(ai_batches.est_tokens, EXCLUDED.est_tokens),
                updated_at = now(),
                completed_at = CASE WHEN EXCLUDED.status IN
                    ('completed', 'failed', 'expired', 'cancelled')
                    THEN COALESCE(ai_batches.completed_at, now()) ELSE NULL END
            """,
            {
                "bid": batch_id,
                "tid": task_id,
                "purpose": purpose,
                "model": event_model,
                "requests": counts.get("requests", 0),
                "completed": counts.get("completed", 0),
                "failed": counts.get("failed", 0),
                "status": status,
                "est": counts.get("est_tokens", 0),
                "payer": payer.kind,
                "payer_id": payer.id,
                "fallback_from": None if batch_id in resumed_ids else fallback_from,
            },
        )
        _record_batch_ids(task_id, [batch_id])

    def on_event(batch_id: str, status: str, counts: BatchEventCounts) -> None:
        with db.transaction():
            record_event(batch_id, status, counts)
        events.publish_task(task_id)

    return on_event


async def run_batched(
    task_id: int,
    shape: TaskShape,
    specs: list,
    *,
    payer: Payer = FLEET,
) -> tuple[list[BatchResult], Choice | BatchProvenance]:
    """Submit using current routing, or collect using persisted batch provenance.

    Collection never resolves current routing or applies a new-spend gate.
    A result's model comes from its own batch row; missing metadata remains
    unknown. User-charged callers book their results instead of the fleet hook.
    """
    purpose = shape.purpose
    existing = pending_batch_ids(task_id)
    if has_batch_work(task_id):
        metadata = _batch_metadata(task_id, existing)
        models = {metadata.get(batch_id, {}).get("model") for batch_id in existing}
        provenance = BatchProvenance(next(iter(models)) if len(models) == 1 else None)
        hook = batch_event_hook(task_id, purpose, None, payer=payer)
        results = await collect_pending(task_id, hook)
        return results, provenance
    specs = snapshot_specs(task_id, specs)
    shape = configured_shape(shape)
    chosen = model_fallback.route(
        shape, override=configured_model(purpose), keyed=routing.keyed_providers()
    )
    logger.info(f"Task {task_id}: {purpose} on {chosen.model} - {chosen.reason}")
    hook = batch_event_hook(
        task_id, purpose, chosen.model, payer=payer, fallback_from=chosen.fallback_from
    )
    results = await submit_or_collect(
        task_id,
        specs,
        chosen.model,
        # An override may reject the shape's default effort. Use the effort
        # resolved for the model actually being submitted. An override once
        # sent the shape's "none" to a model that rejected it: requirements
        # received HTTP 400 for 21,525 lines on 2026-09-04 and 112 on 09-05.
        str(chosen.params.get("reasoning_effort") or shape.resolved_effort() or ""),
        shape.max_output_tokens,
        hook,
        fallback=shape,
        purpose=purpose,
        payer=payer,
        routed=chosen.fallback_from,
    )
    return results, chosen


async def submit_or_collect(
    task_id: int,
    specs: list,
    model: str,
    reasoning_effort: str,
    max_output_tokens: int,
    hook: BatchEventHook,
    *,
    fallback: TaskShape | None = None,
    purpose: str | None = None,
    payer: Payer = FLEET,
    routed: str | None = None,
) -> list[BatchResult]:
    """Submit frozen requests and park, or return persisted results for consumption.

    A retry collects existing work before considering new submission. Request
    snapshots alone remain retryable when no provider batch was accepted.

    `fallback` is the shape whose chain takes the requests a provider refuses
    for exhaustion; `routed` is the model routing chose when `model` is
    already a fallback from it. Without a shape a refusal still marks the
    provider and keeps the accepted waves.
    """
    existing = pending_batch_ids(task_id)
    if has_batch_work(task_id):
        logger.info(f"Task {task_id}: collecting {len(existing)} batch(es)")
        return await collect_pending(task_id, hook)

    # Every batched paid request passes here; collecting, above, never stops
    # for the switch or the cap, because that work is already paid for
    # (api.ai_pause, api.budget.cap).
    ai_pause.check()
    # Every batch runs on the instance's keys, so every submission is held
    # to the weekly cap. Priced with what THIS submission will cost, not just
    # what has been spent: a cap checked against history alone lets one large
    # batch cross it in a single step and refuses on the following cycle,
    # after the money is gone. Before the snapshot, so a refused sweep
    # uploads nothing.
    if specs:
        cap.check_spend_cap(_projected(specs, model, fallback))
    specs = snapshot_specs(task_id, specs)
    if not specs:
        return []
    ids = await _submit(
        task_id,
        specs,
        model,
        reasoning_effort,
        max_output_tokens,
        hook,
        fallback,
        purpose or (fallback.purpose if fallback else None),
        payer,
        routed or model,
    )
    if not ids:
        # Nothing was accepted by the provider; fail normally so the usual
        # retry path applies rather than parking forever.
        raise RuntimeError("no batches were accepted by the provider")
    if not park_awaiting_batch(task_id, ids):
        # ai_batches still records them (the event hook fired on submission),
        # so they are recoverable by hand - but nothing will collect them
        # automatically, which is worth failing loudly over.
        raise RuntimeError(
            f"submitted {len(ids)} batch(es) but task {task_id} was no longer "
            f"claimable; ids recorded in ai_batches: {', '.join(ids)}"
        )
    raise AwaitingBatch()


async def _submit(
    task_id: int,
    specs: list,
    model: str,
    effort: str,
    max_output_tokens: int,
    hook: BatchEventHook,
    shape: TaskShape | None,
    purpose: str | None,
    payer: Payer,
    primary: str,
) -> list[str]:
    """Submit, moving what a provider refuses for exhaustion along the chain.

    Accepted waves are kept whatever happens after them: they are paid for
    and their ids are already in the task payload. A fallback is priced
    against the weekly spend cap before it is sent, so a dearer model is held
    to the same cap; the accepted waves already hold their reservations
    there. When nothing further can run, the task parks on what was
    accepted, or fails with the provider's reason.
    """
    ids: list[str] = []
    tried = {model}
    while True:
        try:
            accepted = await dispatch.submit_batches(
                specs, model, effort, max_output_tokens, on_event=_reserving(hook, model, shape)
            )
            refused, unsent = None, []
        except ProviderExhausted as exc:
            refused, accepted, unsent = exc, exc.accepted, exc.unsubmitted
            model_fallback.mark(exc.provider, exc.reason, model=model, purpose=purpose)
        sent = len(specs) - len(unsent)
        if accepted:
            provider = registry.provider_of(model)
            # Only a submission accepted whole clears the mark: waves accepted
            # before a refusal predate it.
            if provider and refused is None:
                model_fallback.clear(provider)
            if model != primary and purpose:
                model_fallback.record(purpose, primary, model, sent)
        ids += accepted
        if refused is None:
            return ids
        blocked = model_fallback.blocked_providers() | {refused.provider}
        choice = (
            model_fallback.next_for(shape, primary, tried, blocked) if shape is not None else None
        )
        if choice is None:
            if ids:
                return ids
            raise refused
        try:
            cap.check_spend_cap(_projected(unsent, choice.model, shape))
        except cap.SpendCapReached:
            if ids:
                logger.warning(f"Task {task_id}: fallback to {choice.model} over the spend cap")
                return ids
            raise
        logger.warning(
            f"Task {task_id}: {refused.provider} refused {len(unsent)} request(s) for "
            f"exhaustion; resubmitting on {choice.model}"
        )
        specs, model = unsent, choice.model
        declared = registry.model(model)
        param = declared.reasoning.param if declared else None
        effort = str(choice.params.get(param) or "") if param else ""
        tried.add(model)
        hook = batch_event_hook(task_id, purpose or "", model, payer=payer, fallback_from=primary)


def _reserving(hook: BatchEventHook, model: str, shape: TaskShape | None) -> BatchEventHook:
    """`hook`, then, as the provider accepts each batch, the batch's
    reservation: what `_projected` priced it at, held against the cap and its
    payer's budget until collection settles it (api.budget.reservations).
    After `hook`, which writes the batch's row."""

    def on_event(batch_id: str, status: str, counts: BatchEventCounts) -> None:
        if hook is not None:
            hook(batch_id, status, counts)
        if specs := counts.get("specs"):
            usd, tokens = _projection(specs, model, shape)
            reservations.reserve(batch_id, usd, tokens, completion_window_seconds(batch_id))

    return on_event


def _projected(specs: list, model: str, shape: TaskShape | None) -> Decimal:
    """What a submission is expected to cost (`_projection`)."""
    return _projection(specs, model, shape)[0]


def _projection(specs: list[BatchSpec], model: str, shape: TaskShape | None) -> tuple[Decimal, int]:
    """What a submission is expected to cost, and the tokens it is expected
    to use. A shape prices its declared prompt and its whole output limit.
    Work without one, or whose output limit is a reservation
    (core.fallback.OUTPUT_RESERVED: a person's filter and a managed board,
    whose shape is there only to choose a fallback), is priced on its prompts
    alone, measured from the requests, one request at a time because a
    prompt's length picks its price tier."""
    if shape is not None and shape.purpose not in OUTPUT_RESERVED:
        per_request = shape.est_prompt_tokens + shape.max_output_tokens
        return _per_call(shape, model) * len(specs), per_request * len(specs)
    usd, tokens = Decimal(0), 0
    for spec in specs:
        prompt = (len(spec.instructions) + len(spec.input)) // BATCH_CHARS_PER_TOKEN
        usd += estimate_cost_usd(model, prompt, 0, batched=True) or Decimal(0)
        tokens += prompt
    return usd, tokens


def _per_call(shape: TaskShape | None, model: str) -> Decimal:
    """One request's expected cost: its declared prompt, and its output limit
    unless that is a reservation, as `_projected` prices it."""
    if shape is None:
        return Decimal(0)
    output = 0 if shape.purpose in OUTPUT_RESERVED else shape.max_output_tokens
    cost = estimate_cost_usd(model, shape.est_prompt_tokens, output, batched=shape.batched)
    return cost or Decimal(0)


def _mark_exhausted_results(results: list[BatchResult]) -> None:
    """An accepted batch whose requests came back refused for exhaustion
    marks its provider, so the next sweep routes around it. On 2026-10-31
    batches accepted before the billing hard limit returned 33,365 such
    request errors."""
    seen: set[str] = set()
    for result in results:
        provider = registry.provider_of(result.model)
        if not result.error or provider is None or provider in seen:
            continue
        reason = exhaustion_reason(provider, result.error)
        if reason:
            seen.add(provider)
            model_fallback.mark(provider, reason, model=result.model, purpose=None)


def pending_batch_ids(task_id: int) -> list[str]:
    """The provider batches the task submitted and has not yet collected."""
    row = db.query_one("SELECT payload->'batch_ids' AS ids FROM tasks WHERE id = %s", (task_id,))
    return list(row["ids"]) if row and row["ids"] else []


def resume_parked(task_id: int) -> None:
    """Back to pending for the claim that collects. That claim is not a retry,
    so it is counted in batch_resumes and the retry budget gives it back."""
    db.execute(
        task_history.recorded(
            "UPDATE tasks SET status = 'pending', started_at = NULL, last_heartbeat = NULL, "
            "batch_resumes = batch_resumes + 1 "
            "WHERE id = %s AND status = 'awaiting_batch' RETURNING id, worker, attempts",
            "resumed",
        ),
        (task_id,),
    )
    events.publish_task(task_id)


def has_batch_work(task_id: int) -> bool:
    """True when the task has paid batch work to collect rather than new work
    to submit: batches still pending, a checkpointed collection, or result
    receipts already stored. A handler that sees it skips selection and
    submission and only collects."""
    row = db.query_one(
        "SELECT payload->'batch_ids' AS ids, "
        "payload->'batch_collection_checkpointed' AS collected FROM tasks WHERE id=%s",
        (task_id,),
    )
    return bool(row and (row["ids"] or row["collected"] is True)) or batch_results.has_results(
        task_id
    )


async def collect_pending(task_id: int, hook: BatchEventHook) -> list[BatchResult]:
    """Checkpoint paid responses before clearing provider IDs; replay until consumed."""
    # Checkpointing and reading back hold object storage round trips, so both
    # run off the event loop; the bundles the checkpoint verified are reused.
    cache: BundleCache = {}
    existing = pending_batch_ids(task_id)
    if existing:
        metadata = _batch_metadata(task_id, existing)
        results, unfinished = await dispatch.collect_finished_batches(existing, hook)
        for result in results:
            result.model = (
                metadata.get(result.batch_id, {}).get("model") if result.batch_id else None
            )
        await asyncio.to_thread(batch_results.checkpoint, task_id, results, unfinished, cache)
        _mark_exhausted_results(results)
    return await asyncio.to_thread(batch_results.unconsumed, task_id, cache)


def repark_if_unfinished(task_id: int) -> bool:
    """After a handler returns: if its payload still names batches, the run
    collected only part of its work and the task waits on the rest. True when
    it was parked again; the caller must then not finish it."""
    remaining = pending_batch_ids(task_id)
    if not remaining:
        return False
    return park_awaiting_batch(task_id, remaining)
