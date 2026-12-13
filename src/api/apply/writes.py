"""Answer drafting tasks: queueing a person's draft request, reserving which
answers a task drafts, and applying each drafted answer only to the
generation it reserved.

A reservation bumps the answer's `draft_revision` and records it on the
task, so a result lands only if nobody edited the answer since; an edit in
between makes the result `superseded` rather than overwriting the person.
"""

from __future__ import annotations

import datetime
import logging
from collections.abc import Mapping
from typing import Any

from api import db, events, queue, task_admission
from api.ai import batch_results
from api.budget import booking
from api.task_priority import Priority
from core.shapes import APPLICATION_TASK

logger = logging.getLogger(__name__)
# The ledgers group by this and the shape resolves on it, so it is read off the
# declaration rather than spelled twice.
PURPOSE = APPLICATION_TASK.purpose


def enqueue_drafts(user_id: int, job_id: int, payload: dict[str, Any]) -> task_admission.Admission:
    """Queue a person's drafts for one posting, unless drafts for it are
    already in flight, and reserve the answers in the transaction that
    admits the task. A worker therefore never sees the task without its
    reservation, and the request supersedes parked automatic work before
    any worker starts it."""
    with db.transaction():
        admission = task_admission.admit(
            "application_draft",
            {"user_id": user_id, "job_id": job_id},
            payload,
            priority=Priority.INTERACTIVE,
        )
        if admission.task_id is not None:
            reserve_task(admission.task_id, user_id)
    if admission.task_id is not None:
        events.publish_task(admission.task_id)
    return admission


def reserve_task(task_id: int, user_id: int, rows: list[dict] | None = None) -> dict[str, dict]:
    """Persist answer generations before any provider submission.

    A manual task reserves at enqueue time, so its intent supersedes parked
    automatic work before a worker starts it. Replays reuse the reservation.
    """
    with db.transaction():
        task = db.query_one("SELECT kind, payload FROM tasks WHERE id = %s FOR UPDATE", (task_id,))
        if task is None:
            raise LookupError("draft task no longer exists")
        payload = task["payload"]
        requests = dict(payload.get("draft_requests") or {})
        if rows is None:
            rows = _answers_named_by(payload, user_id)
        wanted = {(r["job_id"], r["key"]) for r in rows}
        answers = db.query(
            "SELECT id, job_id, key, question, draft, turns, draft_revision FROM application_answers "
            "WHERE user_id = %s AND job_id = ANY(%s) ORDER BY id FOR UPDATE",
            (user_id, sorted({job_id for job_id, _ in wanted})),
        )
        selected = {}
        for answer in answers:
            if (answer["job_id"], answer["key"]) not in wanted:
                continue
            custom_id = f"{answer['job_id']}|{answer['key']}"
            if custom_id in (payload.get("draft_results") or {}):
                continue
            if custom_id in requests:
                saved = requests[custom_id]
                if (
                    saved["answer_id"] == answer["id"]
                    and saved["revision"] == answer["draft_revision"]
                ):
                    selected[custom_id] = {**saved, "question": answer["question"]}
                continue
            if task["kind"] == "application_sweep" and _sweep_must_leave(user_id, answer):
                continue
            revision = answer["draft_revision"] + 1
            db.execute(
                "UPDATE application_answers SET draft_revision = %s WHERE id = %s",
                (revision, answer["id"]),
            )
            requests[custom_id] = {"answer_id": answer["id"], "revision": revision}
            selected[custom_id] = {**requests[custom_id], "question": answer["question"]}
        queue.merge_payload(task_id, {"draft_requests": requests})
        return selected


def _answers_named_by(payload: dict, user_id: int) -> list[dict]:
    """The answers a task's payload asks for: its job's, limited to its
    `keys` when it names some."""
    return db.query(
        "SELECT job_id, key FROM application_answers WHERE user_id = %s AND job_id = %s "
        "AND (%s::text[] IS NULL OR key = ANY(%s)) ORDER BY id",
        (
            user_id,
            payload["job_id"],
            payload.get("keys") or None,
            payload.get("keys") or None,
        ),
    )


def _sweep_must_leave(user_id: int, answer: dict) -> bool:
    """Whether the automatic sweep must not draft this answer: the person
    has touched it, or a manual draft for its job is already queued."""
    # An explicit clear is still an edit. Null alone cannot tell
    # it apart from an answer nobody has drafted or touched.
    if answer["draft"] is not None or answer["turns"]:
        return True
    return bool(
        db.query_one(
            "SELECT 1 FROM tasks WHERE kind = 'application_draft' "
            "AND status IN ('pending','running','awaiting_batch','waiting') "
            "AND (payload->>'user_id')::bigint = %s "
            "AND (payload->>'job_id')::bigint = %s LIMIT 1",
            (user_id, answer["job_id"]),
        )
    )


def apply_result(
    user_id: int,
    request: dict | None,
    answer: str | None,
    usage: Mapping[str, int | None],
    key_source: str,
    model: str | None,
    kind: str,
    *,
    batched: bool,
) -> str:
    """Book consumed usage and apply only the reserved answer generation.

    The consumer's transaction must also acknowledge its result identity.
    This nested transaction participates in that same database connection.
    """
    with db.transaction():
        booking.record_tokens(user_id, key_source, PURPOSE, model, usage, batched=batched)
        if answer is None:
            return "failed"
        if not request or "answer_id" not in request or "revision" not in request:
            return "unknown_request"
        turn = {
            "role": "assistant",
            "kind": kind,
            "text": answer,
            "at": datetime.datetime.now(datetime.UTC).isoformat(),
        }
        written = db.execute_count(
            "UPDATE application_answers SET draft = %s, model = %s, turns = turns || %s::jsonb, "
            "updated_at = now(), draft_revision = draft_revision + 1 "
            "WHERE id = %s AND user_id = %s AND draft_revision = %s",
            (answer, model, db.jsonb([turn]), request["answer_id"], user_id, request["revision"]),
        )
        return "written" if written else "superseded"


def record_result(
    task_id: int,
    user_id: int,
    custom_id: str,
    answer: str | None,
    usage: Mapping[str, int | None],
    key_source: str,
    model: str | None,
    kind: str,
    *,
    batched: bool,
) -> int:
    """Apply one result of a draft task once, recording its outcome on the
    task so a replay changes nothing. Returns 1 when the answer was written."""
    with db.transaction():
        task = db.query_one("SELECT payload FROM tasks WHERE id = %s FOR UPDATE", (task_id,))
        if task is None:
            raise LookupError("draft task no longer exists")
        payload = task["payload"]
        recorded = dict(payload.get("draft_results") or {})
        if custom_id in recorded:
            return 0
        request = (payload.get("draft_requests") or {}).get(custom_id)
        outcome = apply_result(
            user_id, request, answer, usage, key_source, model, kind, batched=batched
        )
        recorded[custom_id] = outcome
        queue.merge_payload(task_id, {"draft_results": recorded})
    if outcome in {"unknown_request", "superseded"}:
        logger.info("Draft task %s result %s was not applied: %s", task_id, custom_id, outcome)
    return int(outcome == "written")


def outcome_note(task_id: int) -> str:
    """The task's result outcomes, live and batched, as a "; 3 written,
    1 superseded" suffix for its status line, or "" when there are none."""
    task = db.query_one(
        "SELECT payload->'draft_results' AS results FROM tasks WHERE id = %s", (task_id,)
    )
    results = (task or {}).get("results") or {}
    counts = {}
    for value in results.values():
        counts[value] = counts.get(value, 0) + 1
    for outcome, count in batch_results.outcome_counts(task_id).items():
        counts[outcome] = counts.get(outcome, 0) + count
    if not counts:
        return ""
    return "; " + ", ".join(
        f"{count} {outcome.replace('_', ' ')}" for outcome, count in sorted(counts.items())
    )


def progress_counts(task_id: int, minimum_total: int) -> tuple[int, int]:
    """(written, expected) answers across the task's batched and live results."""
    done, total = batch_results.progress_counts(task_id)
    task = db.query_one("SELECT payload FROM tasks WHERE id = %s", (task_id,))
    payload = (task or {}).get("payload") or {}
    live = payload.get("draft_results") or {}
    done += sum(outcome == "written" for outcome in live.values())
    return done, max(minimum_total, total + len(live), len(payload.get("draft_requests") or {}))
