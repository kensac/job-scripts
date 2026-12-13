"""A task's life: the claim that proves it is still ours, its progress, its
end, and the parent a chunk reports to.

The lifecycle knows no kind by name. What a parent kind does once its chunks
finish is declared with the kind (tasks.registry.CHUNKS_FINISHED) and handed
in by the worker that finalizes it.

Every write here is guarded by the claim, because `status` alone cannot say
who owns a row: the reaper requeues a stale task and another worker claims it
back, and both states look identical to the worker that lost it.
"""

from __future__ import annotations

import datetime
import logging
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from typing import Any, Literal, LiteralString, NamedTuple

from api import db, events, task_history

logger = logging.getLogger(__name__)


# The kinds a splitter enqueues under a waiting parent (park_waiting). A
# parent's progress sums its children of these kinds, and it is finalized once
# none of them is still live.
CHUNK_KINDS = ["run_filter_chunk", "reverify_chunk", "run_filter_batch_chunk"]

# What a parent kind does once none of its chunks is live, given the parent's
# payload: the projection its run decided. Runs after the parent's end has
# committed; a failure is logged and leaves the parent ended.
type ChunksFinished = Callable[[dict[str, Any]], object]


class TaskClaim(NamedTuple):
    """Proof that this worker still holds the task it claimed.

    `status` alone cannot express ownership: the reaper requeues a stale task
    to 'pending' and another worker claims it back to 'running', so both states
    look identical to the worker that lost it. attempts is incremented by the
    claim itself, which makes (worker, attempts) a generation stamp - any
    re-claim, by any host including this one, invalidates every claim before
    it.
    """

    task_id: int
    worker: str
    attempts: int


_current_claim: ContextVar[TaskClaim | None] = ContextVar("_current_claim", default=None)


def set_current_claim(claim: TaskClaim | None) -> None:
    """Called by the worker loop around a handler run. Nothing else claims
    tasks, so nothing else sets this."""
    _current_claim.set(claim)


def claim_guard(task_id: int) -> tuple[LiteralString, dict[str, Any]]:
    """The SQL tail and params that restrict a lifecycle write to the worker
    that still owns `task_id`.

    Outside the worker loop there is no claim to check - direct handler calls
    and tests - and the write stays as unrestricted as it was before.
    """
    claim = _current_claim.get()
    if claim is None or claim.task_id != task_id:
        return "", {}
    return " AND worker = %(_claim_worker)s AND attempts = %(_claim_attempts)s", {
        "_claim_worker": claim.worker,
        "_claim_attempts": claim.attempts,
    }


class Deferred(Exception):
    """The task goes back to pending, unclaimed until not_before, with no
    attempt spent: the host's slot for this address is not open yet."""

    def __init__(self, not_before: datetime.datetime) -> None:
        super().__init__(f"deferred until {not_before:%H:%M:%S}")
        self.not_before = not_before


def finish(task_id: int, status: Literal["done", "failed"], error: str | None = None) -> None:
    """Ends the task and closes out its batch lifecycle.

    Only running tasks can be finished; an admin 'cancelled' status sticks, and
    a worker that lost the claim must not finish the run that took it over.

    batch_ids are dropped when the task is done, because that is the one point
    where the batches they name are provably spent. Leaving them behind lets a
    later re-run of the same row collect those outputs again and write
    verdicts from scraped text old enough to predate a closure. A retry
    *within* the run keeps them: that is the reattach path, and it is what
    stops paid work being resubmitted. A failed task keeps them too: the
    batches they name were never collected, so the ids are what a recovery of
    the task reattaches to, and a filter chunk that failed holding them keeps
    its urls from being bought again (tasks.board).
    """
    owned, owned_params = claim_guard(task_id)
    db.execute(
        task_history.recorded(
            f"""
            UPDATE tasks SET status = %(status)s, error = %(error)s, finished_at = now(),
                payload = CASE WHEN %(status)s = 'done'
                               THEN COALESCE(payload, '{{}}'::jsonb) - 'batch_ids'
                               ELSE payload END
            WHERE id = %(tid)s AND status = 'running'{owned}
            RETURNING id, worker, attempts, error
            """,
            status,
            detail=("error",),
        ),
        {
            "status": status,
            "error": error,
            "tid": task_id,
            **owned_params,
        },
    )
    events.publish_task(task_id)


def fail_unavailable_payload(task_id: int, error: str) -> None:
    """Fails a task whose stored payload could not be read, without spending
    the attempt, and marks it for operator recovery
    (tasks.runtime.payload_recovery.retry)."""
    owned, owned_params = claim_guard(task_id)
    db.execute(
        task_history.recorded(
            "UPDATE tasks SET status='failed',error=%(error)s,finished_at=now(),"
            "attempts=GREATEST(attempts-1,0),"
            "payload=COALESCE(payload,'{}'::jsonb) || "
            '\'{"payload_recovery":{"reason":"payload_unavailable"}}\'::jsonb '
            f"WHERE id=%(tid)s AND status='running'{owned} RETURNING id, worker, attempts, error",
            "failed",
            detail=("error",),
        ),
        {"tid": task_id, "error": error, **owned_params},
    )
    events.publish_task(task_id)


def cancelled(task_id: int) -> bool:
    """True once this task is no longer running: cancelled, finished, or
    requeued by the reaper. A handler checks it between steps and stops."""
    row = db.query_one("SELECT status FROM tasks WHERE id = %s", (task_id,))
    return not row or row["status"] != "running"


def parent_cancelled(parent_id: int) -> bool:
    """True when the parent was cancelled (or is gone). Unlike `cancelled`, a
    parent that is waiting on its chunks is not running and still counts as
    live."""
    row = db.query_one("SELECT status FROM tasks WHERE id = %s", (parent_id,))
    return not row or row["status"] == "cancelled"


def update_parent_progress(parent_id: int) -> None:
    """Sets a waiting parent's `done` to the sum of its chunks' `done`."""
    agg = db.query_one(
        "SELECT COALESCE(SUM((progress->>'done')::int), 0) AS done FROM tasks "
        "WHERE kind = ANY(%s) AND parent_id = %s",
        (CHUNK_KINDS, parent_id),
    )
    db.execute(
        "UPDATE tasks SET progress = jsonb_set(COALESCE(progress, '{}'::jsonb), "
        "'{done}', to_jsonb(%s::int)), last_heartbeat = now() "
        "WHERE id = %s AND status = 'waiting'",
        (agg["done"] if agg else 0, parent_id),
    )
    events.publish_task(parent_id)


def maybe_finalize_parent(parent_id: int, chunks_finished: Mapping[str, ChunksFinished]) -> None:
    """Ends a waiting parent once none of its chunks is live: failed if any
    chunk failed, done otherwise. Then runs its kind's entry in
    `chunks_finished`, if it has one, to project what the run decided."""
    update_parent_progress(parent_id)
    # Serialize the live-child check with explicit payload recovery. Otherwise
    # a finalizer can count a failed child, then overwrite the parent's state
    # after recovery has already requeued that child.
    with db.transaction():
        parent = db.query_one(
            "SELECT kind,payload,status FROM tasks WHERE id=%s FOR UPDATE", (parent_id,)
        )
        if not parent or parent["status"] != "waiting":
            return
        live = db.query_one(
            "SELECT COUNT(*) AS c FROM tasks WHERE kind = ANY(%s) "
            "AND parent_id = %s AND status IN ('pending','running','awaiting_batch')",
            (CHUNK_KINDS, parent_id),
        )
        if live and live["c"]:
            return
        failed = db.query_one(
            "SELECT COUNT(*) AS c FROM tasks WHERE kind = ANY(%s) "
            "AND parent_id = %s AND status='failed'",
            (CHUNK_KINDS, parent_id),
        )
        n_failed = failed["c"] if failed else 0
        db.execute(
            task_history.recorded(
                "UPDATE tasks SET status=%s,error=%s,finished_at=now() WHERE id=%s "
                "AND status='waiting' RETURNING id, worker, attempts, error",
                "failed" if n_failed else "done",
                detail=("error",),
            ),
            (
                "failed" if n_failed else "done",
                f"{n_failed} chunk(s) failed" if n_failed else None,
                parent_id,
            ),
        )
    follow_up = chunks_finished.get(parent["kind"])
    if follow_up is not None:
        try:
            follow_up(parent["payload"] or {})
        except Exception:
            logger.exception(f"{parent['kind']} follow-up failed for task {parent_id}")
    events.publish_task(parent_id)


def reconcile_chunks(chunks_finished: Mapping[str, ChunksFinished]) -> None:
    """Worker housekeeping: cancels the pending chunks of a cancelled parent,
    and finalizes any waiting parent whose chunks all ended without the
    worker finalizing it (a chunk cancelled or reaped, for instance)."""
    db.execute(
        task_history.recorded(
            "UPDATE tasks SET status = 'cancelled', error = 'parent cancelled', "
            "finished_at = now() WHERE kind = ANY(%s) AND status = 'pending' "
            "AND parent_id IN (SELECT id FROM tasks WHERE status = 'cancelled') "
            "RETURNING id, worker, attempts, error",
            "cancelled",
            detail=("error",),
        ),
        (CHUNK_KINDS,),
    )
    for r in db.query(
        """
        SELECT id FROM tasks t WHERE t.status = 'waiting'
        AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.kind = ANY(%s)
            AND c.parent_id = t.id
            AND c.status IN ('pending', 'running', 'awaiting_batch'))
        """,
        (CHUNK_KINDS,),
    ):
        maybe_finalize_parent(r["id"], chunks_finished)


def _write_progress(
    task_id: int, progress: dict[str, Any], *, running_only: bool, payload: dict[str, Any] | None
) -> int:
    # The heartbeat rides along with progress, so this write has to respect the
    # claim too: a worker that lost the task would otherwise keep proving the
    # liveness of the run that replaced it, and the reaper would never see it.
    owned, owned_params = claim_guard(task_id)
    merge: LiteralString = "payload = payload || %(payload)s, " if payload else ""
    running: LiteralString = " AND status = 'running'" if running_only else ""
    # progress_at moves ONLY when the value differs. A handler that reports
    # the same numbers again has not advanced, and stamping it would make a
    # stalled handler indistinguishable from a working one - the same
    # mistake as a timer-driven heartbeat, one column along.
    statement: str = (
        f"UPDATE tasks SET {merge}progress = %(progress)s, last_heartbeat = now(), "
        f"    progress_at = CASE WHEN progress IS DISTINCT FROM %(progress)s "
        f"                       THEN now() ELSE progress_at END "
        f"WHERE id = %(tid)s{running}{owned}"
    )
    if payload:
        # A stored place to resume from is a step; progress alone is not, a
        # pull reports it every minute and the row keeps the latest.
        statement = task_history.recorded(
            statement + " RETURNING id, worker, attempts, progress->'label' AS label",
            "checkpointed",
            detail=("label",),
        )
    return db.execute_count(
        statement,
        {
            "progress": db.jsonb(progress),
            "payload": db.jsonb(payload),
            "tid": task_id,
            **owned_params,
        },
    )


def set_progress(
    task_id: int, done: int, total: int, label: str, extra: dict[str, Any] | None = None
) -> None:
    """Records how far the task has got, and its heartbeat.

    `extra` is for counts a handler wants queryable afterwards (what an
    ingest fetched, kept, cached, failed to fetch). The label is for a
    person; the health detectors read the keys."""
    _write_progress(
        task_id,
        {"done": done, "total": total, "label": label, **(extra or {})},
        running_only=False,
        payload=None,
    )
    events.publish_task(task_id)


def checkpoint(
    task_id: int,
    done: int,
    total: int,
    label: str,
    extra: dict[str, Any] | None = None,
    *,
    payload: dict[str, Any] | None = None,
) -> bool:
    """set_progress for a handler that resumes from its payload: `payload`
    keys merge in the same statement as the progress, so a resumed run never
    reads progress that its checkpoint did not reach. Writes only while the
    task is running and still ours; False means stop. The one way a handler
    stores where to resume (docs/agents/observability.md, "A handler that is
    put back continues"); a checkpoint with `payload` is a step in the
    task's history.

    Publishes nothing: a caller checkpoints inside its own transaction, and
    the publish is an HTTP call that would hold that transaction's locks."""
    return (
        _write_progress(
            task_id,
            {"done": done, "total": total, "label": label, **(extra or {})},
            running_only=True,
            payload=payload,
        )
        == 1
    )


def park_waiting(task_id: int, total: int, label: str) -> None:
    """A parent hands its work to the chunks it enqueued and waits on them;
    maybe_finalize_parent ends it. Only the run that still holds the claim
    parks: a worker that lost it would otherwise park the run that replaced it."""
    owned, owned_params = claim_guard(task_id)
    db.execute(
        task_history.recorded(
            "UPDATE tasks SET status = 'waiting', progress = %(progress)s "
            f"WHERE id = %(tid)s AND status = 'running'{owned} RETURNING id, worker, attempts",
            "waiting",
        ),
        {
            "progress": db.jsonb({"done": 0, "total": total, "label": label}),
            "tid": task_id,
            **owned_params,
        },
    )
    events.publish_task(task_id)
