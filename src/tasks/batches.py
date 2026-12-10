"""Resumes tasks parked on provider batches."""

from __future__ import annotations

import collections
import logging
from typing import Any, Literal

from api import db
from api.budget import reservations
from api.config import legacy_get_config
from tasks.runtime import resume_parked, set_progress

logger = logging.getLogger(__name__)


def _record_progress(progress: dict[str, Any]) -> None:
    """Write back each batch's status and counts from the poll's status call.

    The poll fetches every in-flight batch's status each minute to decide
    whether to resume, so writing it back costs no request. Without it
    `ai_batches.status` keeps whatever the submitting task last wrote: a
    batch reported `validating` for two hours while the provider had it
    `in_progress` at 446 of 501 requests. Work in flight then reads as stuck,
    and a batch that genuinely stalls looks like one that is fine.

    `completed_at` mirrors the submit-time hook rather than inventing a second
    rule for when a batch finished.
    """
    for batch_id, state in progress.items():
        if not state.status:
            continue
        db.execute(
            """
            UPDATE ai_batches SET status = %(status)s, updated_at = now(),
                requests = GREATEST(requests, %(total)s),
                completed = GREATEST(completed, %(completed)s),
                failed_count = GREATEST(failed_count, %(failed)s),
                completed_at = CASE WHEN %(status)s IN
                    ('completed', 'failed', 'expired', 'cancelled')
                    THEN COALESCE(completed_at, now()) ELSE NULL END
            WHERE provider_batch_id = %(bid)s
            """,
            {
                "status": state.status,
                # GREATEST because a provider that briefly reports fewer
                # completed than we already recorded should not walk the
                # number backwards - progress here is monotonic by nature.
                "total": state.total,
                "completed": state.completed,
                "failed": state.failed,
                "bid": batch_id,
            },
        )


async def handle_poll_batches(task_id: int, payload: dict[str, Any]) -> None:
    """Resumes tasks whose provider batches have finished.

    This is the half that makes parking safe: without it a parked task would
    wait forever. It only asks the provider for status - it never downloads
    output - so checking every in-flight batch costs about as much as checking
    one, and the handler that resumes does the actual collection.
    """
    # Before the early return: a batch whose task failed or was cancelled
    # holds its reservation until this runs, parked tasks or none.
    released = reservations.release_unsettleable()
    parked = db.query(
        "SELECT id, kind, payload FROM tasks WHERE status = 'awaiting_batch' ORDER BY id"
    )
    if not parked:
        set_progress(task_id, 0, 0, "nothing awaiting batches")
        return

    # Each vendor guarantees a terminal state inside its own completion window
    # (core.batch.completion_window_seconds), so past it a finished batch no
    # longer waits on its siblings, whatever batch_straggler_hours says.
    # A task on several batches resumes early once some have finished and the
    # rest have run past this many hours: the resumed handler collects the
    # finished ones and parks again on the rest (collect_pending). Without it
    # one straggler held every finished batch beside it for the whole window.
    straggler_seconds = int(legacy_get_config("batch_straggler_hours")) * 3600
    polled = collections.Counter([await _poll(task, straggler_seconds) for task in parked])
    resumed, partial, expired = polled["resumed"], polled["partial"], polled["expired"]
    orphaned = _expire_orphans()
    set_progress(
        task_id,
        resumed + partial,
        len(parked),
        f"{resumed} resumed, {partial} resumed on stragglers, {expired} past the completion "
        f"window with nothing finished, {orphaned} orphaned batch row(s) expired, "
        f"{released} spend reservation(s) released",
    )


# What one poll did with a parked task: resumed it with every batch finished
# (or none to wait on), resumed it early on stragglers, left it waiting past
# its completion window with nothing finished, or left it waiting.
_Polled = Literal["resumed", "partial", "expired", "waiting"]


async def _poll(task: dict[str, Any], straggler_seconds: int) -> _Polled:
    """Asks the provider about one parked task's batches and resumes the task
    when there is something to collect."""
    from core.batch import batch_progress, is_terminal

    ids = list((task["payload"] or {}).get("batch_ids") or [])
    if not ids:
        # Parked with nothing to wait for: resume rather than strand it.
        resume_parked(task["id"])
        return "resumed"
    progress = await batch_progress(ids)
    _record_progress(progress)
    states = {k: v.status for k, v in progress.items()}
    # A batch we cannot read a status for is treated as unfinished, so a
    # transient provider error delays a resume instead of dropping results.
    finished = [b for b in ids if is_terminal(states.get(b, ""))]
    if len(finished) == len(ids):
        resume_parked(task["id"])
        return "resumed"
    overdue = _past_window(ids)
    if not finished:
        # A provider batch yields nothing until it is terminal
        # (core.batch.collect_finished_batches), so resuming here collects
        # nothing and parks again. Past the window that is every poll:
        # task 8540662 was resumed 752 times by 2026-10-11, nearly all in the
        # 17 hours after its window passed, on one batch the provider still
        # called in_progress at 203 of 206. It waits parked instead; the batch
        # row and this poll's label show it.
        if overdue:
            logger.warning(
                f"Task {task['id']} batches exceeded their vendor's completion window "
                "and none has finished"
            )
            return "expired"
        return "waiting"
    if overdue or not _younger_than([b for b in ids if b not in finished], straggler_seconds):
        resume_parked(task["id"])
        return "partial"
    return "waiting"


def _ages(where: str, params: tuple) -> dict[str, float]:
    """Seconds since submission per batch id, for the batches `where` selects."""
    rows = db.query(
        "SELECT provider_batch_id, EXTRACT(epoch FROM now() - submitted_at) AS age "
        f"FROM ai_batches WHERE {where}",
        params,
    )
    return {r["provider_batch_id"]: float(r["age"]) for r in rows}


def _past_window(batch_ids: list[str]) -> bool:
    """True when any of these batches is older than its own vendor's window."""
    from core.batch import completion_window_seconds

    ages = _ages("provider_batch_id = ANY(%s)", (batch_ids,))
    return any(age > completion_window_seconds(bid) for bid, age in ages.items())


_UNFINISHED_AND_ORPHANED = """status NOT IN ('completed', 'failed', 'expired', 'cancelled')
          AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.id = ai_batches.task_id
                          AND t.status IN ('awaiting_batch', 'pending', 'running', 'waiting'))"""


def _expire_orphans() -> int:
    """A batch row nothing will ever collect reads as live forever.

    The poll updates a batch's state only through the task parked on it; when
    that task fails or is cancelled the row stays at whatever the provider
    last said. Batch 8423 sat "validating" for five days after its task
    failed at submission on 2026-09-02, on the batches page, as if in flight.
    Past its vendor's completion window with no parked task, the batch is
    terminal on the vendor's side whatever we recorded; expired is the
    honest state, and the reason is on the row's updated_at. It also stamps
    completed_at, as every other terminal write does, because readers count a
    batch without one as in flight.

    Rows older than the shortest window are read, then each is judged by its
    own vendor's window, so a Gemini batch is not expired at OpenAI's 24 hours.
    """
    from core.batch import completion_window_seconds, completion_windows

    ages = _ages(
        f"{_UNFINISHED_AND_ORPHANED} AND submitted_at < now() - make_interval(secs => %s)",
        (min(completion_windows().values()),),
    )
    expired = [bid for bid, age in ages.items() if age > completion_window_seconds(bid)]
    if not expired:
        return 0
    rows = db.query(
        f"""
        UPDATE ai_batches SET status = 'expired', updated_at = now(),
            completed_at = COALESCE(completed_at, now())
        WHERE provider_batch_id = ANY(%s) AND {_UNFINISHED_AND_ORPHANED}
        RETURNING id
        """,
        (expired,),
    )
    return len(rows)


def _younger_than(batch_ids: list[str], seconds: int) -> bool:
    """True while any of these batches was submitted less than `seconds` ago."""
    return bool(
        db.query_one(
            "SELECT 1 FROM ai_batches WHERE provider_batch_id = ANY(%s) "
            "AND submitted_at > now() - make_interval(secs => %s) LIMIT 1",
            (batch_ids, seconds),
        )
    )
