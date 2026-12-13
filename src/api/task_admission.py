"""Admit a request-triggered task once per subject.

A person's upload extraction, an application draft, a source pull, or a
fit of their taste model asked for by hand is enqueued only when no task for
the same subject is already in flight; in_flight finds the one that is. The scheduler's own per-cycle tasks
go through api.queue.enqueue and their dedupe keys instead.

`enqueue` admits a task in its own transaction and announces it. A kind that
must write something with the new task, in the transaction that admits it,
calls `admit` inside its own transaction and announces the task itself: an
application draft reserves its answers that way (api.apply.writes).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from api import db, events, pull_cadence, queue
from api.task_priority import Priority
from core import catalog
from core.pool import in_transaction


class TaskProgress(BaseModel):
    """What `set_progress` writes: how far, out of how much, and a line for a
    person. A handler may add counts it wants queryable afterwards (what an
    ingest fetched, kept, cached, failed to fetch) and the health detectors
    read those keys, so extras are carried rather than dropped.

    The three have defaults because a parent task's progress is written by
    `jsonb_set` on one key, and a row that has reported nothing should read as
    nothing rather than fail the request that asks for it."""

    model_config = ConfigDict(extra="allow")

    done: int = 0
    total: int = 0
    label: str = ""


class InFlight(BaseModel):
    """The task a person is waiting on, as the page shows it.

    Declared here rather than in the router that surfaces it, because the
    columns are this function's and a router copying them is how the two
    drift. `filter_runs` finds its own conflicting task with its own query
    and returns this same shape, which is why `kind` is here: it was already
    in that query, and one model for one idea beats two that agree today."""

    id: int
    kind: str
    status: str
    progress: TaskProgress | None = None
    created_at: datetime.datetime


ACTIVE_STATUSES = ("pending", "running", "awaiting_batch", "waiting")
TASK_STATUSES = ("pending", "waiting", "running", "awaiting_batch", "done", "failed", "cancelled")
# The kinds `enqueue` admits and announces on its own. An application draft
# is admitted by api.apply.writes.enqueue_drafts, which reserves its answers
# in the same transaction.
EnqueuedKind = Literal["extract_upload", "ingest_source", "train_taste"]
TaskKind = Literal["application_draft", EnqueuedKind]


def in_flight(
    kind: TaskKind, subject: dict[str, Any], *, statuses: tuple[str, ...] = ACTIVE_STATUSES
) -> InFlight | None:
    clauses = ["kind = %(kind)s", "status = ANY(%(statuses)s)"]
    params: dict[str, Any] = {"kind": kind, "statuses": list(statuses)}
    for index, (key, value) in enumerate(subject.items()):
        expression = f"payload->>%(key{index})s"
        if isinstance(value, int):
            expression = f"({expression})::bigint"
        clauses.append(f"{expression} = %(value{index})s")
        params[f"key{index}"] = key
        params[f"value{index}"] = value
    return db.query_one_as(
        InFlight,
        "SELECT id, kind, status, progress, created_at FROM tasks WHERE "
        + " AND ".join(clauses)
        + " ORDER BY id DESC LIMIT 1",
        params,
    )


@dataclass(frozen=True)
class Admission:
    task_id: int | None = None
    conflict: InFlight | None = None


def enqueue(
    kind: EnqueuedKind,
    subject: dict[str, Any],
    payload: dict[str, Any],
    *,
    priority: Priority,
    scheduled: bool = False,
    dedupe_key: str | None = None,
) -> Admission:
    """Admit `kind` for `subject` in a transaction of its own and announce
    the new task once it is committed."""
    with db.transaction():
        admission = admit(
            kind, subject, payload, priority=priority, scheduled=scheduled, dedupe_key=dedupe_key
        )
    if admission.task_id is not None:
        events.publish_task(admission.task_id)
    return admission


def admit(
    kind: TaskKind,
    subject: dict[str, Any],
    payload: dict[str, Any],
    *,
    priority: Priority,
    scheduled: bool = False,
    dedupe_key: str | None = None,
) -> Admission:
    """Insert `kind` for `subject` unless a task for it is in flight, with
    the subject's row locked so two requests cannot both enqueue. The
    admission names the new task, or the conflicting one, or neither when
    the subject needs no task now.

    `priority` says whether a person is waiting on it (api.task_priority).
    A conflicting task still pending is raised to it, since the person now
    waits on that one.

    Runs in the caller's transaction, which holds the lock until it commits;
    the caller announces the task after that (events.publish_task)."""
    if scheduled and kind != "ingest_source":
        raise ValueError("scheduled admission requires an ingest source")
    if not in_transaction():
        raise RuntimeError("admit runs inside the caller's transaction")
    # Lock a stable domain row, including when no task exists yet. Upload
    # already locks jobs while upserting, so every extraction writer uses
    # that same lock rather than introducing a second lock order.
    if kind == "ingest_source":
        owner = db.query_one(
            f"SELECT active, {pull_cadence.INTERVAL_SQL} AS interval_hours "
            "FROM sources s WHERE name = %(source)s FOR UPDATE",
            {"source": subject["source"], **pull_cadence.params()},
        )
    elif kind == "train_taste":
        # A person's fit: their own row, so two clicks queue one fit.
        owner = db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (subject["user_id"],))
    else:
        owner = db.query_one(
            "SELECT j.id, p.status AS extraction_status FROM jobs j "
            "LEFT JOIN posting_uploads p ON p.job_id = j.id WHERE j.id = %s FOR UPDATE OF j",
            (subject["job_id"],),
        )
    if owner is None:
        raise LookupError("task subject no longer exists")
    statuses = ("pending",) if scheduled else ACTIVE_STATUSES
    conflict = in_flight(kind, subject, statuses=statuses)
    if conflict:
        if conflict.status == "pending":
            queue.raise_priority([conflict.id], priority)
        return Admission(conflict=conflict)
    if scheduled:
        if not owner["active"]:
            return Admission()
        # Scheduled hourly pulls may queue behind a running pull. Longer
        # source intervals also respect recent successful/in-flight work.
        if owner["interval_hours"] > 1 and db.query_one(
            "SELECT 1 FROM tasks WHERE kind = 'ingest_source' "
            "AND payload->>'source' = %s AND status IN ('running', 'done') "
            "AND created_at > now() - make_interval(hours => %s)",
            (subject["source"], owner["interval_hours"]),
        ):
            return Admission()
    if kind == "extract_upload":
        if payload.get("force"):
            catalog.set_extraction_status(subject["job_id"], "pending")
        elif owner["extraction_status"] != "pending":
            return Admission()
    return Admission(
        task_id=queue.insert(kind, {**payload, **subject}, dedupe_key, priority=priority)
    )
