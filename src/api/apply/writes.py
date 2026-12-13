"""Every write to `application_answers`: a form's questions, the questions
a person pastes, their edits and refinements, and the drafting tasks that
answer them.

A drafting task reserves the answers it drafts: the reservation bumps the
answer's `draft_revision` and records it on the task, so a result lands
only if nobody edited the answer since; an edit in between makes the result
`superseded` rather than overwriting the person. Every edit, instruction and
refinement advances the same revision.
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

# What an answer row shows: the application view's columns, returned by
# every write a person makes.
ANSWER_COLUMNS = "key, question, source, required, draft, turns, model, updated_at"


def _turn(role: str, kind: str, text: str) -> dict[str, str]:
    """One entry of an answer's back-and-forth."""
    return {
        "role": role,
        "kind": kind,
        "text": text,
        "at": datetime.datetime.now(datetime.UTC).isoformat(),
    }


def ensure_answer_rows(
    user_id: int, job_id: int, questions: list[dict[str, Any]], *, task_id: int | None = None
) -> None:
    """An answer row for each form question (key, label, required), its
    question text kept current. A row whose question text changed moves to a
    new draft revision, unless task `task_id` holds the reservation for its
    current revision."""
    with db.transaction():
        # Admission locks job -> task -> answers. Inserts also acquire a job
        # foreign-key lock, so take that first rather than after answer locks.
        db.query_one("SELECT id FROM jobs WHERE id = %s FOR KEY SHARE", (job_id,))
        task = (
            db.query_one("SELECT payload FROM tasks WHERE id = %s FOR UPDATE", (task_id,))
            if task_id
            else None
        )
        reserved = (task["payload"].get("draft_requests") or {}) if task else {}
        db.query(
            "SELECT id FROM application_answers WHERE user_id = %s AND job_id = %s ORDER BY id FOR UPDATE",
            (user_id, job_id),
        )
        for question in sorted(questions, key=lambda value: value["key"]):
            owned_revision = reserved.get(f"{job_id}|{question['key']}", {}).get("revision")
            db.execute(
                """
                INSERT INTO application_answers (user_id, job_id, key, question, source, required)
                VALUES (%s, %s, %s, %s, 'form', %s)
                ON CONFLICT (user_id, job_id, key) DO UPDATE
                    SET question = EXCLUDED.question, required = EXCLUDED.required,
                        draft_revision = CASE
                            WHEN application_answers.question IS DISTINCT FROM EXCLUDED.question
                             AND application_answers.draft_revision IS DISTINCT FROM %s
                            THEN application_answers.draft_revision + 1
                            ELSE application_answers.draft_revision END
                """,
                (
                    user_id,
                    job_id,
                    question["key"],
                    question["label"],
                    bool(question.get("required")),
                    owned_revision,
                ),
            )


def add_pasted_question(
    user_id: int, job_id: int, key: str, question: str, required: bool
) -> dict[str, Any]:
    """A question pasted in from a form this code cannot read, as an answer
    row. Pasting the same key again changes only whether it is required."""
    row = db.query_one(
        f"""
        INSERT INTO application_answers (user_id, job_id, key, question, source, required)
        VALUES (%s, %s, %s, %s, 'manual', %s)
        ON CONFLICT (user_id, job_id, key) DO UPDATE SET required = EXCLUDED.required
        RETURNING {ANSWER_COLUMNS}
        """,
        (user_id, job_id, key, question, required),
    )
    assert row is not None  # an upsert with RETURNING always yields its row
    return row


def delete_pasted_question(user_id: int, job_id: int, key: str) -> bool:
    """Remove a pasted question with its answer. False when there is no
    pasted question with that key; a form's own questions are never removed."""
    return bool(
        db.query_one(
            "DELETE FROM application_answers WHERE user_id = %s AND job_id = %s AND key = %s "
            "AND source = 'manual' RETURNING id",
            (user_id, job_id, key),
        )
    )


def record_edit(user_id: int, job_id: int, key: str, draft: str) -> dict[str, Any] | None:
    """The person's own edit, kept as the draft and as a turn, so a later
    refinement starts from what they wrote. An empty draft clears it. None
    when there is no such answer."""
    return db.query_one(
        f"""
        UPDATE application_answers
           SET draft = NULLIF(%s, ''), turns = turns || %s::jsonb, updated_at = now(),
               draft_revision = draft_revision + 1
         WHERE user_id = %s AND job_id = %s AND key = %s
        RETURNING {ANSWER_COLUMNS}
        """,
        (draft, db.jsonb([_turn("user", "edit", draft)]), user_id, job_id, key),
    )


def record_instruction(
    user_id: int, job_id: int, key: str, instruction: str
) -> dict[str, Any] | None:
    """The person's request to rewrite an answer, appended as a turn. It
    advances the revision the rewrite is then held against
    (`record_refinement`), and the row comes back with that `draft_revision`.
    None when there is no such answer."""
    return db.query_one(
        "UPDATE application_answers SET draft_revision = draft_revision + 1, "
        "turns = turns || %s::jsonb, updated_at = now() "
        "WHERE user_id = %s AND job_id = %s AND key = %s "
        f"RETURNING {ANSWER_COLUMNS}, draft_revision",
        (db.jsonb([_turn("user", "instruction", instruction)]), user_id, job_id, key),
    )


def record_refinement(
    user_id: int, job_id: int, key: str, answer: str, model: str, revision: int
) -> dict[str, Any] | None:
    """A model's rewrite, written only while the answer is still at
    `revision`, the one its instruction left. None, writing nothing, when the
    person changed the answer while the model ran."""
    return db.query_one(
        f"""
        UPDATE application_answers
           SET draft = %s, model = %s, turns = turns || %s::jsonb, updated_at = now(),
               draft_revision = draft_revision + 1
         WHERE user_id = %s AND job_id = %s AND key = %s AND draft_revision = %s
        RETURNING {ANSWER_COLUMNS}
        """,
        (
            answer,
            model,
            db.jsonb([_turn("assistant", "refine", answer)]),
            user_id,
            job_id,
            key,
            revision,
        ),
    )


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
        written = db.execute_count(
            "UPDATE application_answers SET draft = %s, model = %s, turns = turns || %s::jsonb, "
            "updated_at = now(), draft_revision = draft_revision + 1 "
            "WHERE id = %s AND user_id = %s AND draft_revision = %s",
            (
                answer,
                model,
                db.jsonb([_turn("assistant", kind, answer)]),
                request["answer_id"],
                user_id,
                request["revision"],
            ),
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
