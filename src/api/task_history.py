"""A task's history: every step it took, in `task_events`.

A task row says where the task is now and is overwritten at every step, so
a retry, a reap, a deferral or a change of worker erases the step before it.
Each statement that moves a task also appends one event per row it moved
(`recorded`), in the same statement, so the history cannot disagree with the
row: both commit or neither does. Not a trigger: the writes stay visible in
the code that makes them, and a trigger on tasks is a lock taken at
migration time behind every open writer (core.migration_locks).

The events, with what `detail` carries:

- `enqueued`: `dedupe_key` and `parent_id` when the task has them, and
  `priority` when a person is waiting on it (api.task_priority). An enqueue
  that lost its dedupe key to an existing task inserted nothing, so it is not
  a step of any task and writes no event.
- `prioritised`: `priority`. A person asked for work already queued, and the
  pending task was raised to wait no longer than a new one would.
- `claimed`: `attempt` is the claim's generation stamp.
- `deferred`: `not_before`, when a host's slot reopens; the attempt is given
  back.
- `checkpointed`: `label`. A resumable handler stored where it is in its
  payload (tasks.runtime.checkpoint with `payload`). Progress alone is not
  recorded: a pull reports it every minute and the row keeps the latest.
- `parked`: waiting on provider batches, `batch_ids`. `resumed`: its batches
  landed and it is pending again.
- `waiting`: a parent handed its work to its chunks.
- `requeued`: `error`, a transient failure put it back.
- `draining`: its worker is stopping and lets it run on to `until`;
  `likely` when the kind's recent runs say whether it ends by then
  (api.worker_lifecycle.drain).
- `released`: its worker stopped (a deploy) and gave it back unspent;
  `reason` is `window_closed`, `would_not_finish` or `second_signal`.
- `reaped`: its heartbeat lapsed and the reaper put it back; `worker` is the
  worker it was taken from.
- `recovered`: payload recovery put a failed task back.
- `done`, `failed`, `cancelled`: `error` when the row has one. A task
  cancelled with its parent (api.queue.cancel_tree) says which.
- `retried`: an admin asked for an ended task again; `retry` is the id of
  the new task that does it (api.task_admission.retry). The ended task's
  row is not touched. The new task's `enqueued` carries the dedupe key
  `retry:<id of this task>`, so each names the other.

A step that writes the task row is recorded by wrapping that write in
`recorded`. A step that does not (a signal, say) calls `record`.
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from typing import Any, Literal, LiteralString, get_args, overload

from pydantic import BaseModel

from api import db
from api.connections import Keyset, PageInfo, decode_cursor, page_of, position_of

type TaskEventKind = Literal[
    "enqueued",
    "prioritised",
    "claimed",
    "deferred",
    "checkpointed",
    "parked",
    "resumed",
    "waiting",
    "requeued",
    "draining",
    "released",
    "reaped",
    "recovered",
    "done",
    "failed",
    "cancelled",
    "retried",
]
"""Every step a task can take: the one place a new kind is declared (and
described in the module docstring). Writers and readers name kinds only
through this type."""

EVENTS: tuple[TaskEventKind, ...] = get_args(TaskEventKind.__value__)


def _known(event: str) -> None:
    if event not in EVENTS:
        raise ValueError(f"unknown task event {event!r}")


def _detail(columns: tuple[str, ...]) -> str:
    """The named returned columns that are not null, as a JSON object; NULL
    when all are."""
    if not columns:
        return "NULL"
    for column in columns:
        if not column.isidentifier():
            raise ValueError(f"not a column name: {column!r}")
    pairs = ", ".join(f"'{c}', {c}" for c in columns)
    return f"NULLIF(jsonb_strip_nulls(jsonb_build_object({pairs})), '{{}}'::jsonb)"


@overload
def recorded(
    statement: LiteralString,
    event: TaskEventKind,
    *,
    detail: tuple[LiteralString, ...] = ...,
    worker: LiteralString = ...,
) -> LiteralString: ...
@overload
def recorded(
    statement: str, event: TaskEventKind, *, detail: tuple[str, ...] = ..., worker: str = ...
) -> str: ...
def recorded(
    statement: str, event: TaskEventKind, *, detail: tuple[str, ...] = (), worker: str = "worker"
) -> str:
    """`statement`, a write that moves a task, extended to record `event`
    for every tasks row it wrote, in the same statement, so the row and its
    history commit together. Its result is `statement`'s own.

    `statement` is an INSERT or UPDATE of tasks whose RETURNING names `id`,
    `attempts`, the column `worker` names (default the row's worker), and
    each column in `detail`: the row as the step left it. A data-modifying
    CTE runs once whether or not the outer query reads it."""
    _known(event)
    if not worker.isidentifier():
        raise ValueError(f"not a column name: {worker!r}")
    return f"""
        WITH changed AS ({statement}),
        recorded AS (
            INSERT INTO task_events (task_id, event, worker, attempt, detail)
            SELECT id, '{event}', {worker}, attempts, {_detail(detail)} FROM changed)
        SELECT * FROM changed"""


def record(
    task_id: int,
    event: TaskEventKind,
    *,
    worker: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append `event` to a task's history for a step that does not write the
    task row itself (a signal sent to the task, or consumed by it). Runs on
    the caller's transaction when there is one, so the step and the write it
    describes commit together; `attempt` is the task's attempts now.

    A step that does write the row goes through `recorded` instead, so the
    row and its history cannot disagree. A new event is added to `EVENTS`
    and described in this module's docstring."""
    _known(event)
    db.execute(
        "INSERT INTO task_events (task_id, event, worker, attempt, detail) "
        "SELECT id, %s, %s, attempts, %s FROM tasks WHERE id = %s",
        (event, worker, db.jsonb(detail) if detail is not None else None, task_id),
    )


class TaskEvent(BaseModel):
    id: int
    at: datetime.datetime
    event: TaskEventKind
    worker: str | None
    attempt: int
    detail: dict[str, Any] | None


class TaskHistory(BaseModel):
    """A connection (api.connections) of one task's events, oldest first."""

    nodes: list[TaskEvent]
    page_info: PageInfo
    total_count: int


# A task's events in the order they happened: ids are handed out as they are
# written, and the primary key (task_id, id) is the index this walks.
_IN_ORDER = Keyset(
    sort="id", sort_type="bigint", tie="id", tie_type="bigint", descending=False, nullable=False
)


def history(task_id: int, first: int, after: str | None) -> TaskHistory | None:
    """The first `first` of a task's events after the cursor `after`; None
    when there is no such task."""
    if db.query_one("SELECT 1 FROM tasks WHERE id = %s", (task_id,)) is None:
        return None
    query = {"task": task_id}
    position = decode_cursor(after, query) if after else None
    args: dict[str, Any] = {"task": task_id, "limit": first + 1}
    rows = db.query_as(
        TaskEvent,
        f"""
        SELECT id, at, event, worker, attempt, detail FROM task_events
        WHERE task_id = %(task)s AND {_IN_ORDER.after(position, args)}
        ORDER BY {_IN_ORDER.order_by()} LIMIT %(limit)s
        """,
        args,
    )
    total = db.query_one("SELECT count(*) AS c FROM task_events WHERE task_id = %s", (task_id,))
    nodes, page_info = page_of(rows, first, query, lambda r: position_of(r.id, r.id))
    return TaskHistory(nodes=nodes, page_info=page_info, total_count=total["c"] if total else 0)


def latest(task_ids: Sequence[int]) -> dict[int, TaskEvent]:
    """Each named task's most recent step, by task id; a task with no
    recorded step is absent. One probe of the primary key per task, read
    backwards, so a page of tasks costs a page of index reads."""
    rows = db.query(
        """
        SELECT t.id AS task_id, e.id, e.at, e.event, e.worker, e.attempt, e.detail
        FROM unnest(%s::bigint[]) AS t(id)
        CROSS JOIN LATERAL (
            SELECT id, at, event, worker, attempt, detail FROM task_events
            WHERE task_id = t.id ORDER BY id DESC LIMIT 1) e
        """,
        (list(task_ids),),
    )
    return {r.pop("task_id"): TaskEvent.model_validate(r) for r in rows}
