"""A person's filter run, from the ingest that schedules it to the board it
updates.

Every ingest calls tasks.ingest.schedule_filter_runs, which enqueues one
run_all_filters per entitled person per cycle. That run (`_run_filters`)
takes the person's candidate postings, drops the ones already decided,
screened out by title, or answered by a near copy, and splits the rest into
chunks: run_filter_batch_chunk for scheduled work on the shared key,
run_filter_chunk otherwise. A single live chunk runs inline; otherwise the
parent parks as waiting. Each chunk judges its postings, live or through a
provider batch that parks the chunk until poll_batches resumes it, and the
worker finalizes the parent after its last chunk
(tasks.runtime.lifecycle.maybe_finalize_parent). Both a finished chunk and the
finalized parent add the postings that now pass every filter to the person's
working set (tasks.board.materialize_passing).
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, NamedTuple

from api import db, metrics, model_choice, page_refresh, prompt_screens, run_configs, task_jobs
from api.budget import booking, entitlements
from api.budget.entitlements import Entitlement, load_config
from api.config_keys.boards import VERIFY_NEAR_COPY_REUSE
from api.config_keys.fleet import FILTER_BATCH_CHUNK_SIZE, FILTER_CHUNK_SIZE
from api.model_calls import Payer
from api.task_jobs import run_jobs
from api.verdict_equivalence import answering_models
from core import pay_screen
from core.page_fetches import get_contents
from core.payloads.objects import MAX_CONNECTIONS, PayloadStore
from core.screening import screen
from core.verdicts import reads
from core.verdicts.ledger import add_ai_results, ai_result_row, decided_custom_urls
from tasks import batch_policy
from tasks.board import (
    candidates_for,
    in_flight_urls,
    materialize_passing,
    submission_exclusions,
)
from tasks.filtering.execution import (
    ExecutionHooks,
    FilterSnapshot,
    execute_batch,
    execute_live,
    fallback_config,
    prepare_content,
)
from tasks.runtime import (
    cancelled,
    collect_pending,
    enqueue,
    has_batch_work,
    parent_cancelled,
    park_waiting,
    set_progress,
    submit_or_collect,
    update_parent_progress,
)

logger = logging.getLogger(__name__)


def _personal_hooks(
    task_id: int,
    user_id: int,
    ent: Entitlement | None,
    cfg: model_choice.AIConfig | None,
    flt: dict[str, Any],
    parent_id: int | None,
    *,
    resumed_batch: bool = False,
) -> ExecutionHooks:
    """The person-specific effects of judging a chunk: who pays, the weekly
    budget, cancellation through the parent, and the parent's progress.

    A resumed batch is collecting work already paid for on the shared key,
    so it needs no entitlement or config and is never stopped by the budget.
    """

    def progress(done: int, total: int, label: str) -> None:
        set_progress(task_id, done, total, label)
        if parent_id:
            update_parent_progress(parent_id)

    def complete() -> None:
        if parent_id:
            materialize_passing(user_id)
            update_parent_progress(parent_id)

    key_source = "owner" if resumed_batch or cfg is None else cfg.key_source
    return ExecutionHooks(
        verdict_label=f"user{user_id}:{flt['name']}",
        key_source=key_source,
        payer=Payer(user_id=user_id),
        purpose="filter",
        record_usage=lambda usage, model, batched: booking.record_tokens(
            user_id,
            "owner" if batched else key_source,
            "filter",
            model,
            usage,
            batched=batched,
        ),
        budget_exceeded=lambda: bool(
            not resumed_batch
            and key_source == "owner"
            and ent is not None
            and ent.weekly_token_budget is not None
            and entitlements.spent_this_week(user_id) >= ent.weekly_token_budget
        ),
        cancelled=lambda: cancelled(task_id) or bool(parent_id and parent_cancelled(parent_id)),
        progress=progress,
        complete=complete,
    )


async def _run_live(
    task_id: int,
    user_id: int,
    ent: Entitlement,
    cfg: model_choice.AIConfig,
    flt: dict[str, Any],
    jobs: list[dict[str, Any]],
    parent_id: int | None = None,
) -> None:
    """Judge `jobs` with one live call each, charged as the person's config says."""
    await execute_live(
        task_id,
        cfg,
        FilterSnapshot.from_mapping(flt),
        jobs,
        _personal_hooks(task_id, user_id, ent, cfg, flt, parent_id),
    )


def _take_twin_verdicts(
    todo: list[dict[str, Any]], flt: dict[str, Any], model: str, held: set[str]
) -> list[dict[str, Any]]:
    """The postings in `todo` still to read once their near copies are counted.

    A same-source twin (core.near_copy) already decided by this filter and
    model gives its verdict, as a row marked filter-near-copy that costs
    nothing. A twin a live chunk holds, or one earlier in `todo`, is read
    instead and the rest wait for it. Verification copies only the verdicts a
    twin holds when it is verified, and the filter answers later: 2,708 of
    60,799 paid filter reads in the 7 days to 2026-10-18 were a twin's second.
    """
    if not todo or not VERIFY_NEAR_COPY_REUSE.read():
        return todo
    keys = {
        row["url"]: (row["source"], row["near_copy_key"])
        for row in db.query(
            "SELECT url, source, near_copy_key FROM jobs "
            "WHERE url = ANY(%s) AND near_copy_key IS NOT NULL",
            ([job["url"] for job in todo] + sorted(held),),
        )
    }
    wanted = {keys[job["url"]] for job in todo if job["url"] in keys}
    if not wanted:
        return todo
    decided = {
        (row["source"], row["near_copy_key"]): row
        for row in db.query(
            reads.latest_per(
                "j.source, j.near_copy_key",
                "j.source, j.near_copy_key, v.status, v.reason, v.filter_name, v.parsed_json",
                "(j.source, j.near_copy_key) IN (SELECT * FROM unnest(%s::text[], %s::text[])) "
                "AND NOT (j.url = ANY(%s::text[])) AND v.check_type = 'custom' "
                "AND v.prompt_hash = %s AND v.model = ANY(%s)",
                join="JOIN jobs j ON j.url = v.url",
            ),
            (
                [source for source, _ in wanted],
                [key for _, key in wanted],
                [job["url"] for job in todo],
                flt["prompt_hash"],
                answering_models("custom", model),
            ),
        )
    }
    reading = {keys[url] for url in held if url in keys}
    rows, still = [], []
    for job in todo:
        key = keys.get(job["url"])
        if key in decided:
            twin = decided[key]
            rows.append(
                ai_result_row(
                    job["url"],
                    twin["status"],
                    twin["reason"],
                    "custom",
                    model=model,
                    filter_name=twin["filter_name"],
                    prompt_hash=flt["prompt_hash"],
                    parsed_json=twin["parsed_json"],
                    company=job.get("company"),
                    job_title=job.get("title"),
                    config_name="filter-near-copy",
                )
            )
        elif key is None or key not in reading:
            if key is not None:
                reading.add(key)
            still.append(job)
    if rows:
        add_ai_results(rows)
    return still


class Chunk(NamedTuple):
    """One filter's share of a run, judged by one chunk task."""

    transport: Literal["batch", "live"]
    flt: dict[str, Any]
    jobs: list[dict[str, Any]]


def _plan_chunks(
    filters: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    model: str,
    held: set[str],
    use_batch: bool,
) -> list[Chunk]:
    """Each filter's undecided candidates, cut to the configured chunk size.

    A candidate leaves the plan when `model` (or a model grouped with it)
    already answered this filter, when the filter's title screen skips it, or
    when a near copy answers for it (`_take_twin_verdicts`).
    """
    chunks: list[Chunk] = []
    chunk_size = FILTER_CHUNK_SIZE.read()
    batch_chunk_size = FILTER_BATCH_CHUNK_SIZE.read()
    recipes = prompt_screens.title()
    models = answering_models("custom", model)
    urls = [j["url"] for j in candidates]
    transport: Literal["batch", "live"] = "batch" if use_batch else "live"
    size = batch_chunk_size if use_batch else chunk_size
    for flt in filters:
        decided = decided_custom_urls(urls, flt["prompt_hash"], models)
        todo = [j for j in candidates if j["url"] not in decided]
        metrics.CACHED_VERDICTS.inc(len(candidates) - len(todo))
        # A screened posting has no verdict, so without this every run chunked
        # it, read its page and skipped it again: 3,501 of 3,802 batch chunks
        # in the 7 days to 2026-10-10 did only that.
        if recipe := recipes.get(flt["prompt_hash"]):
            todo = [
                j for j in todo if not screen(recipe, title=j["title"], source=j["source"]).skip
            ]
        todo = _take_twin_verdicts(todo, flt, model, held)
        for start in range(0, len(todo), size):
            chunks.append(Chunk(transport, flt, todo[start : start + size]))
    return chunks


def _enqueue_chunks(
    task_id: int,
    user_id: int,
    chunks: list[Chunk],
    *,
    batched: bool,
    ignore_budget: bool,
) -> bool:
    """Enqueue one chunk task per planned chunk under parent `task_id`.
    True when any of them is a batch chunk."""
    # A batch chunk's list is a verified object and its payload holds only the
    # reference and URLs (api.task_jobs): the chunk waits hours at the provider
    # while its payload is rewritten. Every upload finishes before the first
    # chunk exists, so a storage failure raises PayloadUnavailable with nothing
    # split or paid. A live chunk is interactive and keeps its short list inline.
    batch_lists = [chunk.jobs for chunk in chunks if chunk.transport == "batch"]
    refs = []
    if batch_lists:
        store = PayloadStore.from_env()
        with ThreadPoolExecutor(max_workers=MAX_CONNECTIONS) as executor:
            refs = list(executor.map(store.put_verified, batch_lists))
    batch_refs = iter(refs)
    config_ids: dict[int, int] = {}
    for transport, flt, jobs in chunks:
        if flt["id"] not in config_ids:
            config_ids[flt["id"]] = run_configs.intern(
                run_configs.FILTER,
                {k: flt[k] for k in ("name", "prompt", "on_ambiguous", "prompt_hash")},
            )
        enqueue(
            "run_filter_batch_chunk" if transport == "batch" else "run_filter_chunk",
            {
                "parent_id": task_id,
                "user_id": user_id,
                "filter_id": flt["id"],
                "config_id": config_ids[flt["id"]],
                **(
                    task_jobs.reference(task_jobs.FILTER_CHUNKS, jobs, next(batch_refs))
                    if transport == "batch"
                    else {"jobs": jobs}
                ),
                "ignore_budget": ignore_budget,
                "scheduled": batched,
            },
        )
    return bool(batch_lists)


async def _run_filters(
    task_id: int,
    user_id: int,
    filters: list[dict[str, Any]],
    batched: bool = False,
    ignore_budget: bool = False,
) -> None:
    """Split a run of `filters` into chunks: scheduled work on the shared key
    goes to batch chunks, everything else to live ones. A run that fits one
    live chunk is judged here without splitting."""
    ent, cfg = load_config(user_id, ignore_budget)
    use_batch = batched and batch_policy.transport(task_id, cfg) == "batch"
    held = in_flight_urls(user_id)
    candidates = [j for j in candidates_for(user_id) if j["url"] not in held]
    chunks = _plan_chunks(filters, candidates, cfg.model, held, use_batch)
    if not chunks:
        materialize_passing(user_id)
        set_progress(task_id, 0, 0, "everything already decided")
        return
    if len(chunks) == 1 and chunks[0].transport == "live":
        await _run_live(task_id, user_id, ent, cfg, chunks[0].flt, chunks[0].jobs)
        materialize_passing(user_id)
        return
    total = sum(len(chunk.jobs) for chunk in chunks)
    has_batch = _enqueue_chunks(
        task_id, user_id, chunks, batched=batched, ignore_budget=ignore_budget
    )
    # Shown to the person on their filters page, beside done/total.
    park_waiting(
        task_id,
        total,
        "answers arrive in batches, which can take hours"
        if has_batch
        else f"checked in {len(chunks)} parts",
    )


async def handle_run_filter_chunk(task_id: int, payload: dict[str, Any]) -> None:
    """Judge a live chunk. A chunk whose run was scheduled takes the batch path."""
    if batch_policy.scheduled(payload):
        await handle_run_filter_batch_chunk(task_id, payload)
        return
    ent, cfg = load_config(payload["user_id"], bool(payload.get("ignore_budget")))
    await _run_live(
        task_id,
        payload["user_id"],
        ent,
        cfg,
        run_configs.filter_of(payload),
        run_jobs(payload),
        parent_id=payload["parent_id"],
    )


def _settle_by_stated_pay(
    jobs: list[dict[str, Any]], contents: dict[str, Any], flt: dict[str, Any], model: str
) -> list[dict[str, Any]]:
    """Answer, without a call, the postings this filter's pay screen settles
    (core.pay_screen); return the rest. The answer is stored like the
    model's, as a filter-pay-screen row, so the posting is decided and not
    chunked again."""
    recipe = prompt_screens.pay().get(flt["prompt_hash"])
    if not recipe:
        return jobs
    rows, still = [], []
    for job in jobs:
        page = contents.get(job["url"])
        reason = pay_screen.screen(recipe, page.text) if page else None
        if reason is None:
            still.append(job)
            continue
        rows.append(
            ai_result_row(
                job["url"],
                "rejected",
                reason,
                "custom",
                model=model,
                filter_name=flt["name"],
                prompt_hash=flt["prompt_hash"],
                company=job.get("company"),
                job_title=job.get("title"),
                config_name="filter-pay-screen",
            )
        )
    if rows:
        add_ai_results(rows)
    return still


async def handle_run_filter_batch_chunk(task_id: int, payload: dict[str, Any]) -> None:
    """Judge a chunk through one provider batch on the shared key
    (tasks.filtering.execution.execute_batch): submit it and park, or, once
    poll_batches resumes the task, record every verdict that landed."""
    flt = run_configs.filter_of(payload)
    jobs = run_jobs(payload)
    if has_batch_work(task_id):
        await _collect_batch_chunk(task_id, payload, flt, jobs)
        return
    user_id = payload["user_id"]
    parent_id = payload["parent_id"]
    unavailable = int(payload.get("content_unavailable") or 0)
    ent, cfg = load_config(user_id, bool(payload.get("ignore_budget")))
    cfg = fallback_config(cfg)
    if batch_policy.scheduled(payload) and batch_policy.transport(task_id, cfg) == "batch":
        contents, unavailable = await prepare_content(
            task_id,
            jobs,
            cancelled=lambda: cancelled(task_id),
            refresh_page=page_refresh.refresh_page,
        )
        if cancelled(task_id) or (parent_id and parent_cancelled(parent_id)):
            return
    elif cfg.key_source != "owner" or cfg.provider != "openai":
        await _run_live(task_id, user_id, ent, cfg, flt, jobs, parent_id=parent_id)
        return
    else:
        contents = get_contents([job["url"] for job in jobs])
    hooks = _personal_hooks(task_id, user_id, ent, cfg, flt, parent_id)
    excluded = submission_exclusions(
        task_id, user_id, [job["url"] for job in jobs], flt["prompt_hash"], cfg.model
    )
    jobs = [job for job in jobs if job["url"] not in excluded]
    if excluded:
        logger.info(
            "Filter task %s excluded %s decided or owned postings before submission",
            task_id,
            len(excluded),
        )
    jobs = _settle_by_stated_pay(jobs, contents, flt, cfg.model)
    if not jobs:
        hooks.progress(0, 0, "no new reviews: already decided or owned by an earlier chunk")
        hooks.complete()
        return
    await execute_batch(
        task_id,
        cfg,
        FilterSnapshot.from_mapping(flt),
        jobs,
        hooks,
        contents=contents,
        unavailable=unavailable,
        collect=collect_pending,
        submit=submit_or_collect,
    )


async def _collect_batch_chunk(
    task_id: int, payload: dict[str, Any], flt: dict[str, Any], jobs: list[dict[str, Any]]
) -> None:
    """Record the verdicts of a chunk's submitted batches. The work is paid
    for, so the person's config and budget are not consulted again."""
    hooks = _personal_hooks(
        task_id, payload["user_id"], None, None, flt, payload["parent_id"], resumed_batch=True
    )
    await execute_batch(
        task_id,
        None,
        FilterSnapshot.from_mapping(flt),
        jobs,
        hooks,
        contents={},
        unavailable=int(payload.get("content_unavailable") or 0),
        collect=collect_pending,
        submit=submit_or_collect,
    )


async def handle_run_filter(task_id: int, payload: dict[str, Any]) -> None:
    """Run one of the person's filters."""
    flt = db.query_one(
        "SELECT * FROM user_filters WHERE id = %s AND user_id = %s",
        (payload["filter_id"], payload["user_id"]),
    )
    if not flt:
        raise LookupError("unknown filter")
    await _run_filters(
        task_id,
        flt["user_id"],
        [flt],
        batched=batch_policy.scheduled(payload),
        ignore_budget=bool(payload.get("ignore_budget")),
    )


async def handle_run_all_filters(task_id: int, payload: dict[str, Any]) -> None:
    """Run every enabled filter of the person; the run each ingest cycle schedules."""
    filters = db.query(
        "SELECT * FROM user_filters WHERE user_id = %s AND enabled ORDER BY id",
        (payload["user_id"],),
    )
    if filters:
        await _run_filters(
            task_id,
            payload["user_id"],
            filters,
            batched=batch_policy.scheduled(payload),
            ignore_budget=bool(payload.get("ignore_budget")),
        )
