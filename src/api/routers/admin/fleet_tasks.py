"""Admin task queue routes: the queue, a task's history and the tasks
below it, and cancelling and retrying tasks."""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import db, queue, scoping, task_admission, task_history
from api import params as params_
from api.connections import MAX_FIRST
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import require_admin

router = APIRouter()


# Every task status in lifecycle order, which is the order the queue page
# lists them in.
TASK_STATUSES = task_admission.TASK_STATUSES
# The active statuses, in the same order: what a cancel reaches.
CANCELLABLE = tuple(status for status in TASK_STATUSES if status in task_admission.ACTIVE_STATUSES)


class QueuedTask(BaseModel):
    """One row of the queue. `payload` is the task's subject and `progress` is
    what the handler has said about itself so far, both shaped by the kind, so
    neither is declared further.

    `cancellable` is not a column: it is whether the row's status is one a
    cancel would reach, resolved on read so the page does not carry a second
    copy of that list. `retryable` is the same for a retry: an ended task
    that is not below a parent. A retry can still be refused for what the
    task holds (api.task_admission.retry), and says why.
    """

    id: int
    kind: str
    payload: dict[str, Any]
    status: str
    attempts: int
    worker: str | None
    progress: dict[str, Any] | None
    error: str | None
    created_at: datetime.datetime
    started_at: datetime.datetime | None
    last_heartbeat: datetime.datetime | None
    finished_at: datetime.datetime | None
    cancellable: bool
    retryable: bool


class KindStatusCount(BaseModel):
    kind: str
    status: str
    count: int


class TaskQueue(BaseModel):
    """`summary` counts the whole selection, not the page, so a filtered view
    says how much it matched rather than how much it drew.

    `statuses` is the lifecycle in order, which is what lets the page render
    them in that order rather than alphabetically.
    """

    rows: list[QueuedTask]
    has_more: bool
    summary: list[KindStatusCount]
    filters: dict[str, list[str]]
    filterable: list[str]
    statuses: list[str]


@router.get("/tasks")
def list_tasks(
    status: str | None = None,
    kind: str | None = None,
    source: str | None = None,
    worker: str | None = None,
    users: str | None = Query(default=None, alias="user"),
    limit: int = 100,
    before_id: int | None = None,
    user: AuthedUser = Depends(require_admin),
) -> TaskQueue:
    # id-cursor pagination: stable under new tasks arriving while the admin
    # loads more (offset would shift and duplicate rows).
    limit = max(1, min(limit, 500))
    selection_clauses: list[str] = []
    selected_user_ids = scoping.user_ids(users)
    statuses, kinds, sources, workers = (
        params_.csv(status),
        params_.csv(kind),
        params_.csv(source),
        params_.csv(worker),
    )
    params: dict[str, Any] = {"limit": limit + 1}
    if statuses:
        selection_clauses.append("status = ANY(%(status)s)")
        params["status"] = statuses
    if kinds:
        selection_clauses.append("kind = ANY(%(kind)s)")
        params["kind"] = kinds
    if sources:
        # Ingest tasks are most of the queue at 389 boards; this cuts it to
        # one board's history.
        selection_clauses.append("payload->>'source' = ANY(%(source)s)")
        params["source"] = sources
    if workers:
        # A health alert about a worker links here.
        selection_clauses.append("worker = ANY(%(worker)s)")
        params["worker"] = workers
    if selected_user_ids:
        selection_clauses.append(scoping.task())
        params["user_ids"] = selected_user_ids
    selection_where = f"WHERE {' AND '.join(selection_clauses)}" if selection_clauses else ""
    if before_id is not None:
        selection_clauses.append("id < %(before_id)s")
        params["before_id"] = before_id
    page_where = f"WHERE {' AND '.join(selection_clauses)}" if selection_clauses else ""
    rows = db.query_as(
        QueuedTask,
        f"""
        SELECT id, kind, payload, status, attempts, worker, progress, error,
               created_at, started_at, last_heartbeat, finished_at,
               status = ANY(%(cancellable)s) AS cancellable,
               status = ANY(%(retryable)s) AND parent_id IS NULL AS retryable
        FROM tasks {page_where} ORDER BY id DESC LIMIT %(limit)s
        """,
        {
            **params,
            "cancellable": list(CANCELLABLE),
            "retryable": list(task_admission.RETRYABLE_STATUSES),
        },
    )
    summary = db.query_as(
        KindStatusCount,
        f"SELECT kind, status, COUNT(*) AS count FROM tasks "
        f"{selection_where} "
        "GROUP BY kind, status ORDER BY kind, status",
        params,
    )
    return TaskQueue(
        rows=rows[:limit],
        has_more=len(rows) > limit,
        summary=summary,
        filters=params_.applied(
            status=statuses,
            kind=kinds,
            source=sources,
            worker=workers,
            user=scoping.echo(selected_user_ids),
        ),
        filterable=["status", "kind", "source", "worker", "user"],
        statuses=list(TASK_STATUSES),
    )


@router.get("/tasks/{task_id}/events")
def task_events(
    task_id: int,
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_admin),
) -> task_history.TaskHistory:
    """Every step the task took, oldest first (api.task_history). A task
    enqueued before its history was recorded has none."""
    found = task_history.history(task_id, first, after)
    if found is None:
        raise refuse(404, "TASK_NOT_FOUND", "no such task")
    return found


@router.get("/tasks/{task_id}/children")
def task_children(
    task_id: int,
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_admin),
) -> queue.TaskChildren:
    """The tasks directly below this one, oldest first, each with its latest
    step, and the status of everything below it (api.queue.children)."""
    found = queue.children(task_id, first, after)
    if found is None:
        raise refuse(404, "TASK_NOT_FOUND", "no such task")
    return found


class TaskRetried(BaseModel):
    """The new task that does the retried task's work again."""

    task_id: int
    retry_of: int


@router.post("/tasks/{task_id}/retry", status_code=201)
def retry_task(task_id: int, user: AuthedUser = Depends(require_admin)) -> TaskRetried:
    """Queue a failed or cancelled task again, as a new task with the same
    kind and payload (api.task_admission.retry). 409 says why it was
    refused, with `task_id` naming the task that already holds the work
    when that is why."""
    retried = task_admission.retry(task_id)
    if retried is None:
        raise refuse(404, "TASK_NOT_FOUND", "no such task")
    if retried.task_id is None:
        assert retried.refused is not None
        code, message = retried.refused.upper(), task_admission.RETRY_REFUSALS[retried.refused]
        if retried.existing is not None:
            raise refuse(409, code, message, task_id=retried.existing)
        raise refuse(409, code, message)
    return TaskRetried(task_id=retried.task_id, retry_of=task_id)


class TreeCancelled(BaseModel):
    """Every task the cancel reached: the task itself when it was still
    live, and each live task below it."""

    cancelled: list[int]


@router.post("/tasks/{task_id}/cancel-tree")
def cancel_task_tree(task_id: int, user: AuthedUser = Depends(require_admin)) -> TreeCancelled:
    """Cancel a task and every live task below it, at any depth, at once
    (api.queue.cancel_tree). A task already ended keeps its ending."""
    cancelled = queue.cancel_tree(task_id, CANCELLABLE, "cancelled by admin")
    if cancelled is None:
        raise refuse(404, "TASK_NOT_FOUND", "no such task")
    return TreeCancelled(cancelled=cancelled)


class CancelTasksBody(BaseModel):
    # Either specific ids, or a selection by kind / source / status, or both
    # (intersected). A selection cancels everything that matches, however
    # many: "cancel every pending ingest" is one write, not one page of it.
    ids: list[int] | None = Field(default=None, max_length=500)
    kind: str | None = None
    source: str | None = None
    status: str | None = None


class TasksCancelled(BaseModel):
    """`skipped` names only ids the caller asked for by id and that were not
    cancellable. A selection by kind or status cancels whatever matches, so
    there is nothing for it to skip."""

    cancelled: list[int]
    skipped: list[int]


@router.post("/tasks/cancel")
def cancel_tasks(
    body: CancelTasksBody, user: AuthedUser = Depends(require_admin)
) -> TasksCancelled:
    """Cancel queued or in-flight tasks. Running workers notice via their
    mid-task cancellation checks; pending chunks of a cancelled parent are
    swept by the worker's reconciler. A task parked on provider batches
    (awaiting_batch) is cancellable too - it holds no worker, so nothing
    notices otherwise and it would sit until its batches landed."""
    if body.ids is None and body.kind is None and body.source is None and body.status is None:
        raise refuse(400, "NO_SELECTION", "give ids, a kind, a source, or a status")
    if body.status is not None and body.status not in CANCELLABLE:
        raise refuse(400, "NOT_CANCELLABLE", f"status must be one of {', '.join(CANCELLABLE)}")
    cancelled = queue.cancel(
        CANCELLABLE, ids=body.ids, kind=body.kind, status=body.status, source=body.source
    )
    return TasksCancelled(
        cancelled=cancelled,
        skipped=[i for i in (body.ids or []) if i not in cancelled],
    )
