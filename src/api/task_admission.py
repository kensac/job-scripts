"""Admit a request-triggered task once per subject.

A person's upload extraction, an application draft, a source pull, or a
fit of their taste model asked for by hand is enqueued only when no task for
the same subject is already in flight; in_flight finds the one that is. The scheduler's own per-cycle tasks
go through api.queue.enqueue and their dedupe keys instead.

`enqueue` admits a task in its own transaction and announces it. A kind that
must write something with the new task, in the transaction that admits it,
calls `admit` inside its own transaction and announces the task itself: an
application draft reserves its answers that way (api.apply.writes).

`retry` admits an ended task again, for an admin: a new task that copies
it, through the same check a first request of its kind goes through.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Literal, TypeIs

from pydantic import BaseModel, ConfigDict

from api import db, events, queue, task_history
from api.sources import cadence
from api.task_priority import Priority
from core import catalog, payload_versions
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
    drift. `api.filters.runs` finds its own conflicting task with its own query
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
            f"SELECT active, {cadence.INTERVAL_SQL} AS interval_hours "
            "FROM sources s WHERE name = %(source)s FOR UPDATE",
            {"source": subject["source"], **cadence.params()},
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


# What a retry reaches: a task that ended without doing its work.
RETRYABLE_STATUSES = ("failed", "cancelled")

# Payload keys that belong to the run that wrote them, not to the work: the
# provider batches a run submitted and whether it collected them are kept
# under its task id (ai_batches, batch_result_receipts), so a copy that
# carried them would point at another task's receipts.
_RUN_KEYS = ("batch_ids", "batch_collection_checkpointed")

# Each admitted kind's subject: the payload keys `admit` checks for a task
# already in flight, which a retry of that kind goes through as a first
# request does.
_SUBJECTS: dict[EnqueuedKind, tuple[str, ...]] = {
    "extract_upload": ("job_id",),
    "ingest_source": ("source",),
    "train_taste": ("user_id",),
}

type RetryRefusal = Literal[
    "not_ended",
    "child",
    "kind",
    "provider_work",
    "payload_recovery",
    "payload_version",
    "already_retried",
    "in_flight",
    "not_needed",
]

# Why a retry was refused, in words an admin acts on.
RETRY_REFUSALS: dict[RetryRefusal, str] = {
    "not_ended": "only a failed or cancelled task is retried",
    "child": "a task below a parent is retried by retrying its parent",
    "kind": "an application draft is asked for again from its posting, which reserves its answers",
    "provider_work": "it holds provider batches it never collected; "
    "a copy would pay for them again",
    "payload_recovery": "its payload could not be read; restore it and "
    "recover the task with tasks.retry_payload_task",
    "payload_version": "its payload was written in a shape this release no longer writes",
    "already_retried": "it was retried already",
    "in_flight": "a task for the same subject is already in flight",
    "not_needed": "its subject needs no task now",
}


@dataclass(frozen=True)
class Retry:
    """The new task, or why there is none; `existing` names the task that
    already holds the work when that is why."""

    task_id: int | None = None
    refused: RetryRefusal | None = None
    existing: int | None = None


def retry_key(task_id: int) -> str:
    """The dedupe key of a retry of `task_id`: at most one ever exists, and
    its history names the task it retries."""
    return f"retry:{task_id}"


def retry(task_id: int) -> Retry | None:
    """Admit an ended task again: a new task of the same kind with the same
    payload, less the keys bound to the ended run (`_RUN_KEYS`). The ended
    task keeps its row, its ending and its id; its history records that it
    was `retried` and by which task. None when there is no such task.

    A copy rather than the same row put back, because the row is a record
    of what happened and other reads count it (a board's run of failed
    pulls, the health detectors); because its attempts are the claim's
    generation stamp and cannot be given back; and because a parent put
    back would split again beside the chunks it already has. The new task is
    stamped with the payload version this release writes, which is why a
    task whose payload is another version is refused rather than copied,
    and as interactive (api.task_priority): the admin who asked is waiting
    on it.

    Every other payload key is copied, a resume place too, so the copy
    continues where the ended run stopped (docs/agents/observability.md). A
    kind admitted once per subject is admitted through `admit`, so a retry
    cannot queue a second pull of a board or parse of a posting beside one
    in flight. Refused, with nothing written, for a task below a parent, an
    application draft, or a task holding provider batches it never
    collected or a payload no one could read (tasks.runtime.payload_recovery
    keeps those under their own id)."""
    with db.transaction():
        source = db.query_one(
            "SELECT id, kind, status, payload, parent_id, payload_version "
            "FROM tasks WHERE id = %s FOR UPDATE",
            (task_id,),
        )
        if source is None:
            return None
        refused = _retry_refusal(source)
        if refused is not None:
            return Retry(refused=refused)
        key = retry_key(task_id)
        holder = db.query_one("SELECT id FROM tasks WHERE dedupe_key = %s", (key,))
        if holder is not None:
            return Retry(refused="already_retried", existing=holder["id"])
        kind = source["kind"]
        payload = {k: v for k, v in (source["payload"] or {}).items() if k not in _RUN_KEYS}
        if _admitted_once_per_subject(kind):
            subject = {k: payload[k] for k in _SUBJECTS[kind]}
            admission = admit(kind, subject, payload, priority=Priority.INTERACTIVE, dedupe_key=key)
            if admission.conflict is not None:
                return Retry(refused="in_flight", existing=admission.conflict.id)
            new_id = admission.task_id
            if new_id is None:
                return Retry(refused="not_needed")
        else:
            new_id = queue.insert(kind, payload, key, priority=Priority.INTERACTIVE)
            # The key was free under the source's lock, and every retry of
            # this task takes that lock first.
            assert new_id is not None
        task_history.record(task_id, "retried", detail={"retry": new_id})
    events.publish_task(new_id)
    return Retry(task_id=new_id)


def _admitted_once_per_subject(kind: str) -> TypeIs[EnqueuedKind]:
    return kind in _SUBJECTS


def _retry_refusal(source: dict[str, Any]) -> RetryRefusal | None:
    payload = source["payload"] or {}
    if source["status"] not in RETRYABLE_STATUSES:
        return "not_ended"
    if source["parent_id"] is not None:
        return "child"
    if source["kind"] == "application_draft":
        return "kind"
    if payload.get("batch_ids"):
        return "provider_work"
    # Written by tasks.runtime.lifecycle.fail_unavailable_payload.
    if "payload_recovery" in payload:
        return "payload_recovery"
    if source["payload_version"] != payload_versions.current(source["kind"]):
        return "payload_version"
    return None
