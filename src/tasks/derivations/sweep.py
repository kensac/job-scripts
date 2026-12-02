"""Run registered model derivations through one sweep.

Each `Derivation` supplies candidate selection, requests, storage, routing
and an optional app_config switch. The worker schedules every registration in
`tasks.DERIVATIONS`. A disabled switch prevents new submissions, including
at handoff. Already submitted batches are still collected.

`jobs.near_copy_key` stays outside this sweep. It is computed without a model
and records the text verification read. Recomputing it from a newer page could
change the comparison basis. In a 2026-10-10 sample, 2 of 3,000 keyed postings
had keys different from their current pages.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from api import db
from api.ai import batch_results
from api.queue import enqueue
from api.task_admission import ACTIVE_STATUSES
from core.batch import BatchResult, BatchSpec
from core.routing import TaskShape
from tasks import rescrape
from tasks.runtime import (
    batch_event_hook,
    batching,
    consume_result,
    has_batch_work,
    run_batched,
    set_progress,
    submit_or_collect,
)

logger = logging.getLogger(__name__)

Row = dict[str, Any]
# What a collected result asks a registration to store: the result, its
# submitted context and the parsed answer (None for a raw-result store).
Store = tuple[BatchResult, dict[str, Any], Any]


@dataclass(frozen=True)
class Derivation:
    """One derived fact.

    `select(cap, payload)` returns at most `cap` missing or stale candidates.
    Page-text rows provide url, content_row_id and input_content. They also
    provide stored_hash when skip_unchanged is set.

    `requests(rows)` builds batch specs. Collection must keep reading contexts
    submitted by older workers. `store(result, context, answer)` returns a
    receipt outcome; only "written" counts as done. When `answer` is None,
    the store reads the raw result, as embeddings do.

    `store_many(stores)` is the same for a chunk of (result, context, answer),
    returning one outcome each, in order, in as few statements as it can; a
    registration without one stores a chunk a result at a time.

    `shape` uses core.routing and the person's model setting; `model` pins one.
    Without a shape, `model` selects the request endpoint directly.
    """

    kind: str
    purpose: str
    noun: str
    table: str
    per_cycle_key: str
    select: Callable[[int, dict[str, Any]], list[Row]]
    requests: Callable[[list[Row]], list[BatchSpec]]
    store: Callable[[BatchResult, dict[str, Any], Any], str]
    input_chars: int | None
    shape: TaskShape | None = None
    model: str | None = None
    answer: type[BaseModel] | None = None
    context_keys: Sequence[str] = ()
    skip_unchanged: bool = False
    switch: str | None = None
    has_work: Callable[[], bool] | None = None
    store_many: Callable[[list[Store]], list[str]] | None = None

    @property
    def reads_page(self) -> bool:
        return self.input_chars is not None

    async def handle(self, task_id: int, payload: dict[str, Any]) -> None:
        await sweep(task_id, self, payload)

    def schedule(self, cycle: str) -> None:
        schedule(self, cycle)


def _switched_off(derivation: Derivation) -> bool:
    return derivation.switch is not None and not db.get_config(derivation.switch)


def _active(kind: str, before: int | None = None) -> dict[str, Any] | None:
    return db.query_one(
        "SELECT id FROM tasks WHERE kind = %s AND status = ANY(%s) "
        "AND (%s::bigint IS NULL OR id < %s) ORDER BY id LIMIT 1",
        (kind, list(ACTIVE_STATUSES), before, before),
    )


def schedule(derivation: Derivation, cycle: str) -> None:
    """Enqueue one pass when it is switched on, has work, and none is active.

    A pass is capped and then parks on the Batch API, which can take hours,
    so the cycle's dedupe key alone would stack a pass an hour on top of one
    still waiting. The active check stops overlap across cycles.
    """
    if (
        _switched_off(derivation)
        or (derivation.has_work is not None and not derivation.has_work())
        or _active(derivation.kind)
    ):
        return
    enqueue(derivation.kind, {"cycle": cycle}, dedupe_key=f"{derivation.kind}:{cycle}")


async def _submit(
    task_id: int, derivation: Derivation, specs: list[BatchSpec]
) -> list[BatchResult]:
    if derivation.shape is None:
        assert derivation.model is not None, (
            f"{derivation.kind} declares neither a shape nor a model"
        )
        hook = batch_event_hook(task_id, derivation.purpose, derivation.model)
        return await submit_or_collect(task_id, specs, derivation.model, "", 0, hook)
    if derivation.model is None:
        results, _ = await run_batched(task_id, derivation.shape, specs)
        return results
    results, chosen = await run_batched(
        task_id, derivation.shape, specs, allow_configured_override=False
    )
    if chosen.model is not None and chosen.model != derivation.model:
        raise RuntimeError(
            f"{derivation.kind} resolved {chosen.model}, not its pinned {derivation.model}"
        )
    return results


def _prepare(
    derivation: Derivation, result: BatchResult, current: set[tuple[str, int]]
) -> str | Store:
    """Why a collected result stores nothing (an unknown request, a page
    fetched since submission, a failed or unparsable answer), or what it
    stores. `current` holds the (url, content_row_id) pairs still current."""
    context = result.request.context if result.request else None
    if not context or not all(context.get(key) for key in derivation.context_keys):
        return "unknown_request"
    if derivation.answer is None:
        return (result, context, None)
    if derivation.reads_page and (
        (context.get("url") or result.custom_id, context["content_row_id"]) not in current
    ):
        return "superseded"
    if result.error or not result.text:
        return "failed"
    try:
        answer = derivation.answer.model_validate_json(result.text)
    except ValueError:
        logger.warning(f"{derivation.noun} parse failed for {result.custom_id}")
        return "invalid_output"
    return (result, context, answer)


def _current(derivation: Derivation, results: list[BatchResult]) -> set[tuple[str, int]]:
    if not derivation.reads_page:
        return set()
    pairs = []
    for result in results:
        context = (result.request.context if result.request else None) or {}
        pairs.append((context.get("url") or result.custom_id, context.get("content_row_id")))
    return rescrape.current_contents(pairs)


def _outcomes(derivation: Derivation, results: list[BatchResult]) -> list[str]:
    """Each result's receipt outcome, storing what it answers: one read for
    the chunk's page currency, and one store_many where the registration has
    one."""
    current = _current(derivation, results)
    prepared = [_prepare(derivation, result, current) for result in results]
    stores = [p for p in prepared if not isinstance(p, str)]
    if derivation.store_many is not None:
        stored = iter(derivation.store_many(stores) if stores else [])
    else:
        stored = iter([derivation.store(*store) for store in stores])
    return [p if isinstance(p, str) else next(stored) for p in prepared]


def _record_chunk(task_id: int, derivation: Derivation, results: list[BatchResult]) -> None:
    """Store a chunk of results and acknowledge their receipts in one
    transaction. Per result, collection cost a transaction and a page check
    of its own besides the store: classify_locations wrote 535 ms a result on
    gcp-vps in the week to 2026-12-02, 40 ms beside the database."""
    with batch_results.consume_results(task_id, results) as receipts:
        pending = [res for res, receipt in zip(results, receipts, strict=True) if receipt.pending]
        outcomes = iter(_outcomes(derivation, pending))
        for receipt in receipts:
            if receipt.pending:
                receipt.outcome = next(outcomes)


async def sweep(task_id: int, derivation: Derivation, payload: dict[str, Any]) -> None:
    """One pass of a derivation: select up to its per-cycle cap of
    candidates, submit them as one batch, and store each result as it is
    collected. A task resumed with batch work only collects."""
    specs: list[BatchSpec] = []
    if not has_batch_work(task_id):
        if _switched_off(derivation):
            set_progress(task_id, 0, 0, f"{derivation.noun} paused")
            return
        earlier = _active(derivation.kind, before=task_id)
        if earlier:
            # Two passes would select the same candidates and pay for them twice.
            set_progress(
                task_id, 0, 0, f"{derivation.kind} task {earlier['id']} is still in flight"
            )
            return
        rows = derivation.select(int(db.get_config(derivation.per_cycle_key)), payload)
        if derivation.skip_unchanged:
            assert derivation.input_chars is not None
            rows = rescrape.drop_unchanged(
                rows, table=derivation.table, limit=derivation.input_chars
            )
        specs = derivation.requests(rows) if rows else []
        if not specs:
            set_progress(task_id, 0, 0, f"no {derivation.noun} to derive")
            return
        # Selection can outlive an admin changing the switch.
        if _switched_off(derivation):
            set_progress(task_id, 0, 0, f"{derivation.noun} paused")
            return
        set_progress(task_id, 0, len(specs), f"{derivation.noun} batch submitted")
    results = await _submit(task_id, derivation, specs)
    for start in range(0, len(results), batching.COLLECT_CHUNK):
        chunk = results[start : start + batching.COLLECT_CHUNK]
        try:
            _record_chunk(task_id, derivation, chunk)
        except Exception:
            # The chunk rolled back whole. Per result, everything before a
            # poisoned result commits and the poison raises for the retry.
            logger.warning("Task %s: chunk failed, storing it per result", task_id, exc_info=True)
            for result in chunk:
                with consume_result(task_id, result) as receipt:
                    if receipt.pending:
                        [receipt.outcome] = _outcomes(derivation, [result])
        set_progress(task_id, *batch_results.progress_counts(task_id), f"{derivation.noun} derived")
