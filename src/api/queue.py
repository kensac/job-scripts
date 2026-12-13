"""Task enqueueing, cancellation, payload updates, and queue reads.

Routes, health detectors, board refresh, and workers use this module without
importing task handlers. Claim, progress, park, and finish writes belong to
the worker and task runtime owners. `tests/test_task_writes_owned.py` checks
the write boundaries.
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from typing import Any, LiteralString

from pydantic import BaseModel

from api import db, events, task_history, time_zone
from api.config_keys.fetching import (
    DAILY_INGEST_HOUR,
    INGEST_GIVE_UP_AFTER_FAILURES,
    INGEST_RETRY_MAX_HOURS,
)
from api.connections import Keyset, PageInfo, decode_cursor, page_of, position_of
from api.sources import cadence
from api.task_priority import Priority
from core import payload_versions

# The retry budget, which is not the claim count. Every claim increments
# attempts, because (worker, attempts) is the generation stamp a claim's
# writes are guarded by and a repeated stamp would let a lost worker write
# over the run that replaced it. A claim that resumes a parked batch wait is
# not a retry, so resume_parked counts it in batch_resumes and the budget
# subtracts it. Counting resumes against the budget let 404 batch tasks reach
# the cap in the 30 days to 2026-10-04 without a single failure, and two of
# them were then failed at their first real error with 1,198 paid receipts
# unconsumed.
RETRIES_SPENT: LiteralString = "(attempts - batch_resumes)"


def insert(
    kind: str,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
    *,
    priority: Priority = Priority.BACKGROUND,
) -> int | None:
    """Insert a task, recording that it was enqueued; None when another task
    already holds `dedupe_key`. With a key, at most one task per key ever
    exists, so every fleet worker can race to enqueue and exactly one wins.

    Runs on the caller's transaction and publishes nothing: an admission
    path checks for a conflicting task under a lock and inserts in the same
    transaction, and publishes once it commits. `enqueue` is the rest.

    Every task row is written here, so every one is stamped with the payload
    version its kind's writers produce (core.payload_versions), which is what
    lets a claim leave a payload to an image that reads its shape.

    `priority` says whether a person is waiting on it (api.task_priority).
    When the key's task already exists and is still pending, the person now
    waits on that one, so it is raised to `priority`. A task inserted under
    a parent is claimed at least as soon as its parent: whoever waits on the
    parent waits on its parts.

    parent_id is mirrored out of the payload into its own column: it is the
    only payload field that gets queried, and no index can serve
    payload->>'parent_id'. It stays in the payload too so a chunk handler
    reading its own payload is unchanged."""
    row = db.query_one(
        task_history.recorded(
            "INSERT INTO tasks (kind, payload, dedupe_key, parent_id, payload_version, priority) "
            "VALUES (%(kind)s, %(payload)s, %(dedupe_key)s, %(parent_id)s, %(payload_version)s, "
            "  GREATEST(%(priority)s, (SELECT p.priority FROM tasks p WHERE p.id = %(parent_id)s))) "
            "ON CONFLICT (dedupe_key) DO NOTHING "
            "RETURNING id, worker, attempts, dedupe_key, parent_id, "
            "  NULLIF(priority, 0) AS priority",
            "enqueued",
            detail=("dedupe_key", "parent_id", "priority"),
        ),
        {
            "kind": kind,
            "payload": db.jsonb(payload),
            "dedupe_key": dedupe_key,
            "parent_id": payload.get("parent_id"),
            "payload_version": payload_versions.current(kind),
            "priority": int(priority),
        },
    )
    if row:
        return row["id"]
    if dedupe_key is not None and priority > Priority.BACKGROUND:
        existing = db.query_one("SELECT id FROM tasks WHERE dedupe_key = %s", (dedupe_key,))
        if existing:
            raise_priority([existing["id"]], priority)
    return None


def enqueue(
    kind: str,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
    *,
    priority: Priority = Priority.BACKGROUND,
) -> int | None:
    """`insert`, then tell the live feeds a task arrived."""
    task_id = insert(kind, payload, dedupe_key, priority=priority)
    if task_id is not None:
        events.publish_task(task_id)
    return task_id


def raise_priority(task_ids: Sequence[int], priority: Priority) -> None:
    """Raise those of these tasks still pending to `priority`, because a
    person now waits on work that was already queued. A claimed task is past
    the point where priority matters, and none is ever lowered."""
    db.execute(
        task_history.recorded(
            "UPDATE tasks SET priority = %(priority)s "
            "WHERE id = ANY(%(ids)s) AND status = 'pending' AND priority < %(priority)s "
            "RETURNING id, worker, attempts, priority",
            "prioritised",
            detail=("priority",),
        ),
        {"ids": list(task_ids), "priority": int(priority)},
    )


def release_dedupe_key(task_id: int) -> None:
    """Let a task's dedupe key be taken again. For a task that found nothing
    to do when it ran, so the same work asked for later the same cycle or
    day is queued instead of answered by a task that did none of it."""
    db.execute("UPDATE tasks SET dedupe_key = NULL WHERE id = %s", (task_id,))


def merge_payload(task_id: int, data: dict[str, Any], drop: Sequence[str] = ()) -> None:
    """Sets top-level payload keys on a task, removing `drop` first.

    Not claim-guarded, deliberately: these keys record work already done or
    paid for (submitted request ids, collected results, a gate report), and
    losing them because the claim moved would orphan that work. Runs on the
    caller's transaction when there is one."""
    db.execute(
        "UPDATE tasks SET payload = (payload - %s::text[]) || %s WHERE id = %s",
        (list(drop), db.jsonb(data), task_id),
    )


def cancel(
    cancellable: Sequence[str],
    *,
    ids: Sequence[int] | None = None,
    kind: str | None = None,
    status: str | None = None,
    source: str | None = None,
    user_id: int | None = None,
    except_kind: str | None = None,
    reason: str = "cancelled by admin",
) -> list[int]:
    """Cancels every task in a `cancellable` status that matches all the given
    filters, and returns their ids. A running worker notices on its next
    cancellation check; its own lifecycle writes need status 'running'.
    `user_id` matches the person a task's payload names, as every task run
    for one person carries it."""
    clauses: list[LiteralString] = ["status = ANY(%(cancellable)s)"]
    params: dict[str, Any] = {"cancellable": list(cancellable), "reason": reason}
    if ids is not None:
        clauses.append("id = ANY(%(id)s)")
        params["id"] = list(ids)
    if kind is not None:
        clauses.append("kind = %(kind)s")
        params["kind"] = kind
    if status is not None:
        clauses.append("status = %(status)s")
        params["status"] = status
    if source is not None:
        clauses.append("payload->>'source' = %(source)s")
        params["source"] = source
    if user_id is not None:
        clauses.append("payload->>'user_id' = %(user_id)s")
        params["user_id"] = str(user_id)
    if except_kind is not None:
        clauses.append("kind <> %(except_kind)s")
        params["except_kind"] = except_kind
    return _cancel(" AND ".join(clauses), "%(reason)s", params)


# Every task below %(root)s, at any depth, by parent_id: a parent's chunks,
# and theirs. Each step down probes idx_tasks_parent. A child is always
# enqueued after its parent, so the walk cannot cycle.
_DESCENDANTS: LiteralString = """
    WITH RECURSIVE tree AS (
        SELECT id, status FROM tasks WHERE parent_id = %(root)s
        UNION ALL
        SELECT t.id, t.status FROM tasks t JOIN tree ON t.parent_id = tree.id)
"""


def cancel_tree(task_id: int, cancellable: Sequence[str], reason: str) -> list[int] | None:
    """Cancels a task and every task below it (`_DESCENDANTS`) that is in a
    `cancellable` status, in one statement, so no part of the tree is
    cancelled without the rest; a task already ended keeps its ending. The
    task itself records `reason`, each task below it that it was cancelled
    with this one. Returns the ids cancelled, or None when there is no such
    task. A chunk its parent enqueues after this commits is swept by the
    worker's reconciler (tasks.runtime.reconcile_chunks)."""
    if db.query_one("SELECT 1 FROM tasks WHERE id = %s", (task_id,)) is None:
        return None
    return _cancel(
        f"status = ANY(%(cancellable)s) AND (id = %(root)s OR id IN ({_DESCENDANTS} "
        "SELECT id FROM tree))",
        "CASE WHEN id = %(root)s THEN %(reason)s ELSE 'cancelled with task ' || %(root)s END",
        {"cancellable": list(cancellable), "root": task_id, "reason": reason},
    )


def _cancel(where: LiteralString, error: LiteralString, params: dict[str, Any]) -> list[int]:
    """Cancels the tasks `where` selects, each with the error `error`
    computes, recording the step on each, and announces them."""
    rows = db.query(
        task_history.recorded(
            f"""
            UPDATE tasks SET status = 'cancelled', error = {error}, finished_at = now()
            WHERE {where}
            RETURNING id, worker, attempts, error
            """,
            "cancelled",
            detail=("error",),
        ),
        params,
    )
    cancelled = [r["id"] for r in rows]
    for task_id in cancelled:
        events.publish_task(task_id)
    return cancelled


# How a tree reads as one status: as live as its liveliest task and, once
# every task has ended, a failure over a cancellation over done. A tree with
# one chunk still running is running, whatever the rest did.
TREE_PRECEDENCE: tuple[str, ...] = (
    "running",
    "awaiting_batch",
    "waiting",
    "pending",
    "failed",
    "cancelled",
    "done",
)


class TaskChild(BaseModel):
    """A task directly below another, with its latest step from its history
    (api.task_history): what it last did, and when."""

    id: int
    kind: str
    status: str
    attempts: int
    worker: str | None
    progress: dict[str, Any] | None
    error: str | None
    created_at: datetime.datetime
    finished_at: datetime.datetime | None
    last_step: task_history.TaskEvent | None


class TaskChildren(BaseModel):
    """A connection (api.connections) of the tasks directly below a task,
    oldest first, and the status of everything below it at any depth:
    `statuses` counts each status, most live first (TREE_PRECEDENCE), and
    `status` is the first of them, None when nothing is below it."""

    nodes: list[TaskChild]
    page_info: PageInfo
    total_count: int
    statuses: dict[str, int]
    status: str | None


_BY_ID = Keyset(sort="id", sort_type="bigint", tie="id", tie_type="bigint", descending=False)


def children(task_id: int, first: int, after: str | None) -> TaskChildren | None:
    """The first `first` tasks directly below `task_id` after the cursor
    `after`, and the status of its whole tree; None when there is no such
    task."""
    if db.query_one("SELECT 1 FROM tasks WHERE id = %s", (task_id,)) is None:
        return None
    query = {"children_of": task_id}
    position = decode_cursor(after, query) if after else None
    args: dict[str, Any] = {"root": task_id, "limit": first + 1}
    rows = db.query(
        f"""
        SELECT id, kind, status, attempts, worker, progress, error, created_at, finished_at
        FROM tasks WHERE parent_id = %(root)s AND {_BY_ID.after(position, args)}
        ORDER BY {_BY_ID.order_by()} LIMIT %(limit)s
        """,
        args,
    )
    steps = task_history.latest([r["id"] for r in rows[:first]])
    found = [TaskChild(**r, last_step=steps.get(r["id"])) for r in rows]
    nodes, page_info = page_of(found, first, query, lambda c: position_of(c.id, c.id))
    total = db.query_one("SELECT count(*) AS c FROM tasks WHERE parent_id = %s", (task_id,))
    counted = {
        r["status"]: r["count"]
        for r in db.query(
            f"{_DESCENDANTS} SELECT status, count(*) AS count FROM tree GROUP BY status",
            {"root": task_id},
        )
    }
    # Most live first, as the tree's status is read.
    statuses = {s: counted[s] for s in TREE_PRECEDENCE if s in counted}
    return TaskChildren(
        nodes=nodes,
        page_info=page_info,
        total_count=total["c"] if total else 0,
        statuses=statuses,
        status=next(iter(statuses), None),
    )


# What a pull of a source that is off fails with. The task never asked the
# board, so it is not a failed pull and does not count toward a run.
INACTIVE_SOURCE_ERROR = "unknown or inactive source"

# The run of failed pulls since the source's last successful one, read off the
# tasks that already record every pull rather than kept as state beside them.
# It walks idx_tasks_ingest_source_latest: one probe for the last success, one
# range after it. Over all 8,021 sources it took 0.68 s on production
# (2026-10-04), which is why the scheduler asks it only of the sources due.
_FAILURE_RUN = f"""
    SELECT count(*) AS failures, array_agg(f.created_at ORDER BY f.id) AS failed_at,
           max(f.created_at) AS last_failed,
           (array_agg(f.error ORDER BY f.id DESC))[1] AS last_error
    FROM tasks f
    WHERE f.kind = 'ingest_source' AND f.payload->>'source' = s.name
      AND f.status = 'failed' AND f.error IS DISTINCT FROM '{INACTIVE_SOURCE_ERROR}'
      AND f.id > COALESCE((SELECT max(p.id) FROM tasks p
                           WHERE p.kind = 'ingest_source' AND p.payload->>'source' = s.name
                             AND p.status = 'done'), 0)
"""


def failure_runs(sources: list[str] | None = None, at_least: int = 1) -> dict[str, dict[str, Any]]:
    """Each source's run of failed pulls (failures, failed_at in order,
    last_failed, last_error, with the source's active, interval_hours (its
    pull interval, api.sources.cadence) and listings_url), for the named sources
    or every source, where the run is at least `at_least` long."""
    rows = db.query(
        f"""
        SELECT s.name, s.active, {cadence.INTERVAL_SQL} AS interval_hours,
               s.listings_url, run.*
        FROM sources s CROSS JOIN LATERAL ({_FAILURE_RUN}) run
        WHERE (%(names)s::text[] IS NULL OR s.name = ANY(%(names)s)) AND run.failures >= %(at_least)s
        """,
        {"names": sources, "at_least": at_least, **cadence.params()},
    )
    return {r["name"]: r for r in rows}


def daily_pull_anchor(now: datetime.datetime) -> datetime.datetime:
    """The latest daily_ingest_hour, in the instance's time_zone, at or
    before `now`. A board whose interval is a whole number of days is due
    once no pull has started since this, less the days beyond the first, so
    it is pulled at that hour rather than whenever its first pull happened to
    land."""
    local = now.astimezone(time_zone.zone())
    anchor = local.replace(hour=DAILY_INGEST_HOUR.read(), minute=0, second=0, microsecond=0)
    # Compared as instants: two times in one zone compare by their wall
    # clocks, which is wrong for an hour that a DST change skips or repeats.
    if anchor.astimezone(datetime.UTC) > now:
        # Aware arithmetic in one zone keeps the wall-clock hour across DST.
        anchor -= datetime.timedelta(days=1)
    return anchor


def pull_wait_hours(interval_hours: int, failures: int) -> int:
    """How long after its latest failed pull a board waits: its own interval,
    doubled for each further failure in the run, capped at
    ingest_retry_max_hours but never below the interval. So a failure counts
    toward the interval as a success does, and a run backs off from there."""
    cap = INGEST_RETRY_MAX_HOURS.read()
    return max(interval_hours, min(interval_hours * 2 ** (failures - 1), cap))


def backing_off(sources: list[str]) -> set[str]:
    """The sources whose run of failed pulls says to wait. A run that reached
    ingest_give_up_after_failures does not wait: its next pull either succeeds
    or switches the source off (tasks.ingest). That is also what a source
    switched back on by hand gets: one more pull, now."""
    if not sources:
        return set()
    give_up = INGEST_GIVE_UP_AFTER_FAILURES.read()
    now = datetime.datetime.now(datetime.UTC)
    waiting = set()
    for name, run in failure_runs(sources).items():
        if run["failures"] >= give_up:
            continue
        wait = datetime.timedelta(hours=pull_wait_hours(run["interval_hours"], run["failures"]))
        if run["last_failed"] > now - wait:
            waiting.add(name)
    return waiting
