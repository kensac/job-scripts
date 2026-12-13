"""A task's history: every step it took, in `task_events`.

A task row says where the task is now and is overwritten at every step, so
a retry, a reap, a deferral or a change of worker erases the step before it.
Each statement that moves a task also appends one event per row it moved
(`recorded`), in the same statement, so the history cannot disagree with the
row: both commit or neither does. Not a trigger: the writes stay visible in
the code that makes them, and a trigger on tasks is a lock taken at
migration time behind every open writer (core.migration_locks).

The events, with what `detail` carries:

- `enqueued`: `dedupe_key` and `parent_id` when the task has them. An enqueue
  that lost its dedupe key to an existing task inserted nothing, so it is not
  a step of any task and writes no event.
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
- `released`: its worker stopped (a deploy) and gave it back unspent.
- `reaped`: its heartbeat lapsed and the reaper put it back; `worker` is the
  worker it was taken from.
- `recovered`: payload recovery put a failed task back.
- `done`, `failed`, `cancelled`: `error` when the row has one.

A step that writes the task row is recorded by wrapping that write in
`recorded`. A step that does not (a signal, say) calls `record`.
"""

from __future__ import annotations

import datetime
from typing import Any, LiteralString, overload

from pydantic import BaseModel

from api import db
from api.connections import Keyset, PageInfo, decode_cursor, page_of, position_of

EVENTS = (
    "enqueued",
    "claimed",
    "deferred",
    "checkpointed",
    "parked",
    "resumed",
    "waiting",
    "requeued",
    "released",
    "reaped",
    "recovered",
    "done",
    "failed",
    "cancelled",
)


def fields(*columns: LiteralString) -> LiteralString:
    """A detail of the returned `columns` that are not null, by name; NULL
    when all are."""
    pairs = ", ".join(f"'{c}', {c}" for c in columns)
    return f"NULLIF(jsonb_strip_nulls(jsonb_build_object({pairs})), '{{}}'::jsonb)"


# The detail of a step that sets the row's error.
ERROR = fields("error")


@overload
def recorded(
    statement: LiteralString,
    event: LiteralString,
    *,
    detail: LiteralString = ...,
    worker: LiteralString = ...,
) -> LiteralString: ...
@overload
def recorded(statement: str, event: str, *, detail: str = ..., worker: str = ...) -> str: ...
def recorded(statement: str, event: str, *, detail: str = "NULL", worker: str = "worker") -> str:
    """`statement` with one `event` appended to task_events per tasks row it
    wrote, as a single statement whose result is `statement`'s own.

    `statement` is an INSERT or UPDATE of tasks whose RETURNING names `id`,
    `worker` and `attempts`, and whatever `detail` reads. `detail` and
    `worker` are SQL over those returned columns (or a bound parameter of
    the statement): the row as the step left it. A data-modifying CTE runs
    once whether or not the outer query reads it, and both writes commit
    together."""
    if event not in EVENTS:
        raise ValueError(f"unknown task event {event!r}")
    return f"""
        WITH changed AS ({statement}),
        recorded AS (
            INSERT INTO task_events (task_id, event, worker, attempt, detail)
            SELECT id, '{event}', {worker}, attempts, {detail} FROM changed)
        SELECT * FROM changed"""


def record(
    task_id: int, event: str, *, worker: str | None = None, detail: dict[str, Any] | None = None
) -> None:
    """Append `event` to a task's history for a step that does not write the
    task row itself (a signal sent to the task, or consumed by it). Runs on
    the caller's transaction when there is one, so the step and the write it
    describes commit together; `attempt` is the task's attempts now.

    A step that does write the row goes through `recorded` instead, so the
    row and its history cannot disagree. A new event is added to `EVENTS`
    and described in this module's docstring."""
    if event not in EVENTS:
        raise ValueError(f"unknown task event {event!r}")
    db.execute(
        "INSERT INTO task_events (task_id, event, worker, attempt, detail) "
        "SELECT id, %s, %s, attempts, %s FROM tasks WHERE id = %s",
        (event, worker, db.jsonb(detail) if detail is not None else None, task_id),
    )


class TaskEvent(BaseModel):
    id: int
    at: datetime.datetime
    event: str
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


def history(task_id: int, first: int, after: str | None) -> TaskHistory:
    """The first `first` of a task's events after the cursor `after`."""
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
