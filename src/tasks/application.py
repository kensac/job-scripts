"""Drafts for the free-response questions on an application form.

Autofill stops at the paragraph box. The questions are public on four ATSs
(core/fetching/forms.py) and a person pastes the rest; the answer is written from a
resume they keep here, in a style they describe in their own words, about the
posting the board already holds. Drafts are batched like every other
scheduled AI step; the back-and-forth on one draft is a live call because a
person is waiting for it (routers/application.py).

Two tasks write drafts. The sweep (application_sweep, hourly per person
with a resume) reads the forms of the postings on their board and drafts
every untouched question that has no draft yet, so the answer is ready when they open
the posting and the whole day's work rides one half-price batch. The
on-demand task (application_draft) is the button: one posting, drafted or
re-drafted now.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from api import db, model_calls, model_choice, user_settings
from api.ai import live_calls
from api.apply import writes as application_writes
from api.apply.drafting import Draft, Writer, answer_text, draft_input, resume_text, writer
from api.board import visibility
from api.budget import booking
from api.budget.entitlements import load_config
from api.config_keys.applications import (
    APPLICATION_DRAFTS_PER_CYCLE,
    APPLICATION_FORM_READS_PER_CYCLE,
)
from api.model_calls import Payer
from core import catalog
from core.batch.specs import BatchSpec, structured_response_spec
from core.shapes import APPLICATION_TASK
from core.store import get_content
from tasks import batch_policy
from tasks.application_forms import read_form, sync_form_questions
from tasks.runtime import (
    Deferred,
    consume_result,
    has_batch_work,
    run_batched,
    set_progress,
)

logger = logging.getLogger(__name__)

# Forms are read and drafted only for postings still available.
_AVAILABLE = catalog.IS_AVAILABLE.format(job="j")

PURPOSE = application_writes.PURPOSE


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


def auto_draft(user_id: int) -> bool:
    """Whether the sweep drafts for this person. On unless they turned it off
    (prefs.auto_draft = false); the resume is what opts a person in."""
    # Both JSON false and the string "false" turn it off.
    value = user_settings.prefs(user_id).get("auto_draft")
    return value is not False and value != "false"


def _set_draft_progress(task_id: int, label: str, minimum_total: int) -> None:
    done, total = application_writes.progress_counts(task_id, minimum_total)
    set_progress(task_id, done, total, label + application_writes.outcome_note(task_id))


async def _batch_drafts(
    task_id: int, user_id: int, specs: list[BatchSpec], kind: str, *, resumed: bool
) -> int:
    """Submits `specs` as one batch, or collects the task's parked one, and
    applies each draft to its reserved generation. Returns how many were
    written."""
    results, chosen = await run_batched(
        task_id, APPLICATION_TASK, specs, payer=Payer(user_id=user_id)
    )
    done = 0
    for result in results:
        with consume_result(task_id, result) as receipt:
            if not receipt.pending:
                continue
            parsed = None
            if result.error or not result.text:
                logger.warning(
                    "application draft %s: %s", result.custom_id, result.error or "empty"
                )
            else:
                try:
                    parsed = Draft.model_validate_json(result.text)
                except ValueError:
                    logger.warning("application draft %s: unparsable", result.custom_id)
            request = result.request.context if result.request is not None else None
            if request is None:
                # Earlier submissions may have an original task reservation
                # without a full request snapshot. Never invent a generation.
                task = db.query_one(
                    "SELECT payload->'draft_requests' AS requests FROM tasks WHERE id = %s",
                    (task_id,),
                )
                request = ((task or {}).get("requests") or {}).get(result.custom_id)
            receipt.outcome = application_writes.apply_result(
                user_id,
                request,
                answer_text(parsed) if parsed is not None else None,
                model_calls.batch_usage(result.usage),
                "owner",
                result.model if resumed else chosen.model,
                kind,
                batched=True,
            )
            done += int(receipt.outcome == "written")
    return done


def _scheduled_config(task_id: int, user_id: int) -> model_choice.AIConfig:
    _, config = load_config(user_id)
    if config.key_source == "owner":
        # Application batches resolve APPLICATION_TASK independently of the
        # person's interactive model; only credential transport gates this run.
        batch_policy.require_transport(task_id, config)
    return config


def _draft_requests(
    task_id: int, user_id: int, rows: list[dict[str, Any]], w: Writer
) -> list[BatchSpec]:
    """One request per row this task holds the reservation for, keyed
    "job_id|key" (a key never carries a bar), with the reservation as its
    context."""
    postings: dict[str, str] = {}
    specs = []
    reserved = application_writes.reserve_task(task_id, user_id, rows)
    form = _form_questions(user_id, [row["job_id"] for row in rows])
    for row in rows:
        request = reserved.get(f"{row['job_id']}|{row['key']}")
        if request is None:
            continue
        if row["url"] not in postings:
            postings[row["url"]] = get_content(row["url"]) or ""
        specs.append(
            structured_response_spec(
                f"{row['job_id']}|{row['key']}",
                w.instructions,
                draft_input(
                    {
                        "question": request["question"],
                        "company": row["company"],
                        "title": row["title"],
                        "posting": postings[row["url"]],
                        "required": form.required.get((row["job_id"], row["key"])),
                        "siblings": form.questions.get(row["job_id"], []),
                    }
                ),
                Draft,
                context=request,
            )
        )
    return specs


async def _draft_live(
    task_id: int, user_id: int, specs: list[BatchSpec], config: model_choice.AIConfig, kind: str
) -> int:
    """One live call per request, on the person's own key: it has no batch
    endpoint we can bill to them, so drafts run the way their filters do.
    Returns how many drafts were written."""
    done = 0
    for spec in specs:
        with booking.record_parse_failures(user_id, config.key_source, PURPOSE, config.model):
            parsed, usage = await live_calls.parse(config, spec.instructions, spec.input, Draft)
        done += application_writes.record_result(
            task_id,
            user_id,
            spec.custom_id,
            answer_text(parsed) if parsed is not None else None,
            usage,
            config.key_source,
            config.model,
            kind,
            batched=False,
        )
        _set_draft_progress(task_id, "drafting", len(specs))
    return done


async def draft_rows(
    task_id: int,
    user_id: int,
    rows: list[dict[str, Any]],
    resume_id: int | None = None,
    kind: str = "draft",
    *,
    scheduled: bool = False,
) -> int:
    """Write a draft for each row (job_id, url, company, title, key,
    question), for one person, from their candidate section and style: one half-price
    batch on the fleet's key, or live one at a time on their own. Returns
    how many drafts were written. Scheduled callers require batch transport
    on the shared key. Safe to run again from the top: a resumed task
    collects its original results and applies only its own generations."""
    if has_batch_work(task_id):
        return await _batch_drafts(task_id, user_id, [], kind, resumed=True)
    config = _scheduled_config(task_id, user_id) if scheduled else None
    w = writer(user_id, resume_id)
    if w is None:
        raise RuntimeError("no resume on file; add one under settings first")
    specs = _draft_requests(task_id, user_id, rows, w)
    if not specs:
        return 0
    if config is None:
        _, config = load_config(user_id)
    if config.key_source == "owner" and config.provider == "openai":
        # The fleet's sanctioned writer, overridable from the task screen like
        # any other step; the tokens are the person's, booked below, so the
        # standard caller is told not to book them against the fleet as well.
        _set_draft_progress(task_id, f"{len(specs)} draft(s) submitted (half price)", len(specs))
        return await _batch_drafts(task_id, user_id, specs, kind, resumed=False)
    return await _draft_live(task_id, user_id, specs, config, kind)


@dataclass(frozen=True, slots=True)
class _Form:
    required: dict[tuple[int, str], bool]
    questions: dict[int, list[str]]


def _form_questions(user_id: int, job_ids: list[int]) -> _Form:
    """Each question's required flag and every question on each job's form,
    so a draft knows whether its box may stay empty and which stories the
    form's other questions ask for."""
    required: dict[tuple[int, str], bool] = {}
    questions: dict[int, list[str]] = {}
    for q in db.query(
        "SELECT job_id, key, question, required FROM application_answers "
        "WHERE user_id = %s AND job_id = ANY(%s) ORDER BY id",
        (user_id, sorted(set(job_ids))),
    ):
        required[(q["job_id"], q["key"])] = q["required"]
        questions.setdefault(q["job_id"], []).append(q["question"])
    return _Form(required, questions)


async def handle_application_draft(task_id: int, payload: dict[str, Any]) -> None:
    """The button. Payload: user_id, job_id, optional resume_id, keys (only
    these questions), refresh (re-read the form). Drafts every question of
    the posting, drafted before or not."""
    user_id, job_id = payload["user_id"], payload["job_id"]
    if has_batch_work(task_id):
        await draft_rows(task_id, user_id, [], payload.get("resume_id"))
        _set_draft_progress(task_id, "drafts collected", 0)
        return
    job = db.query_one("SELECT id, url, company, title FROM jobs WHERE id = %s", (job_id,))
    if not job:
        raise LookupError("unknown job")
    questions = sync_form_questions(job["url"], refresh=bool(payload.get("refresh")))
    keys = payload.get("keys")
    if questions:
        # The paragraph boxes by default. A one-line box (a URL, a start
        # date) is drafted only when asked for by key: a live Greenhouse form
        # carried seven of them beside two real questions, and a draft for
        # "LinkedIn Profile" is noise the person has to delete.
        ensure_answer_rows(
            user_id,
            job_id,
            [q for q in questions if q.get("kind") == "long" or q["key"] in (keys or [])],
            task_id=task_id,
        )
    rows = db.query(
        "SELECT a.job_id, a.key, a.question, j.url, j.company, j.title "
        "FROM application_answers a JOIN jobs j ON j.id = a.job_id "
        "WHERE a.user_id = %s AND a.job_id = %s"
        + (" AND a.key = ANY(%s)" if keys else "")
        + " ORDER BY a.id",
        (user_id, job_id, keys) if keys else (user_id, job_id),
    )
    if not rows:
        set_progress(task_id, 0, 0, "no questions to answer")
        return
    await draft_rows(task_id, user_id, rows, payload.get("resume_id"))
    _set_draft_progress(task_id, "drafts written", len(rows))


async def handle_application_sweep(task_id: int, payload: dict[str, Any]) -> None:
    """Ahead of need, for one person: read the forms of the postings on
    their board that have not been read (newest first, a bounded number per
    cycle, skipping a host whose slot is closed rather than waiting on it),
    open a row for every paragraph question, and draft every row without a
    draft in one batch. Nothing is re-drafted: the button does that."""
    user_id = payload["user_id"]
    # Collect before reading another cap of forms. On 2026-09-06 the first
    # sweep read 113 forms before submission and 114 more on resume, spending
    # two cycles of reads on one batch and reporting 60 of 158 done.
    if has_batch_work(task_id):
        await draft_rows(task_id, user_id, [], kind="sweep", scheduled=True)
        _set_draft_progress(task_id, "drafts collected", 0)
        return
    other = _earlier_sweep(task_id, user_id)
    if other:
        set_progress(task_id, 0, 0, f"sweep {other['id']} for this person is still in flight")
        return
    if not auto_draft(user_id):
        set_progress(task_id, 0, 0, "automatic drafts are off for this person")
        return
    if not resume_text(user_id, None):
        set_progress(task_id, 0, 0, "no resume on file")
        return
    # Refuse unsupported shared credentials before spending reads. Revalidate
    # in draft_rows after that phase, before reserving answer generations.
    _scheduled_config(task_id, user_id)
    reads_cap = APPLICATION_FORM_READS_PER_CYCLE.read()
    drafts_cap = APPLICATION_DRAFTS_PER_CYCLE.read()

    note = _read_unread_forms(task_id, user_id, reads_cap)
    _open_answer_rows(user_id)
    rows = _undrafted_rows(user_id, drafts_cap)
    if not rows:
        set_progress(task_id, 0, 0, "nothing new to draft" + note)
        return
    await draft_rows(task_id, user_id, rows, kind="sweep", scheduled=True)
    _set_draft_progress(task_id, "drafts written ahead of need" + note, len(rows))


def _earlier_sweep(task_id: int, user_id: int) -> dict[str, Any] | None:
    """An earlier sweep for this person that is still in flight.

    One sweep per person at a time. A parked sweep frees its worker, so
    the next hourly one was claimed while a manual full-board sweep sat on
    its batch (2026-09-07 00:00Z): both selected the same undrafted rows,
    and only the order the batches landed in kept them from drafting the
    same answers twice. The later one waits for the next cycle instead.
    Bounded to a day: the batch poll resumes a parked task once its batch
    is past the provider's completion window (24 h) whatever state it is
    in, so an earlier sweep older than that is a stuck task, not a live
    one, and must not turn one stuck sweep into no sweeps forever.
    """
    return db.query_one(
        """
        SELECT id FROM tasks
        WHERE kind = 'application_sweep' AND id <> %(tid)s
          AND status IN ('pending', 'running', 'awaiting_batch', 'waiting')
          AND (payload->>'user_id')::bigint = %(uid)s
          AND id < %(tid)s
          AND created_at > now() - interval '1 day'
        LIMIT 1
        """,
        {"tid": task_id, "uid": user_id},
    )


def _read_unread_forms(task_id: int, user_id: int, cap: int) -> str:
    """Read up to `cap` unread forms of postings on this person's board,
    newest first. Returns the form-phase note for the task's labels, empty
    when there was nothing to read."""
    # "On their board" is the board's own membership predicate
    # (api.board.visibility.FAST), not a fresh spelling of it.
    unread = db.query(
        visibility.FAST.format(
            columns="j.url",
            extra=(
                f"AND {_AVAILABLE} AND NOT EXISTS "
                "(SELECT 1 FROM application_forms f WHERE f.url = j.url) "
                "ORDER BY j.created_at DESC LIMIT %(n)s"
            ),
        ),
        {"uid": user_id, "n": cap},
    )
    if not unread:
        return ""
    read = skipped = failed = 0
    for r in unread:
        try:
            read_form(r["url"])
            read += 1
        except Deferred:
            skipped += 1
        except Exception:
            failed += 1
    # Kept on the final label too: the form phase is the part that can
    # quietly stall (every host busy, every read failing), and its count
    # is the one thing a person reads off the task afterwards.
    summary = f"forms: {read} read, {skipped} host busy, {failed} failed"
    set_progress(task_id, 0, 0, summary)
    return f" ({summary})"


def _open_answer_rows(user_id: int) -> None:
    """A row for every paragraph question on a board posting whose form is
    read and that this person has no rows for yet."""
    for r in db.query(
        visibility.FAST.format(
            columns=(
                "j.id AS job_id, (SELECT f.questions FROM application_forms f "
                "WHERE f.url = j.url) AS questions"
            ),
            extra=(
                f"AND {_AVAILABLE} "
                "AND EXISTS (SELECT 1 FROM application_forms f "
                "            WHERE f.url = j.url AND f.questions IS NOT NULL) "
                "AND NOT EXISTS (SELECT 1 FROM application_answers a "
                "                WHERE a.user_id = %(uid)s AND a.job_id = j.id)"
            ),
        ),
        {"uid": user_id},
    ):
        ensure_answer_rows(
            user_id, r["job_id"], [q for q in r["questions"] if q.get("kind") == "long"]
        )


def _undrafted_rows(user_id: int, cap: int) -> list[dict[str, Any]]:
    """Up to `cap` answer rows without a draft on postings still on this
    person's board, newest posting first."""
    on_board = [
        r["id"]
        for r in db.query(
            visibility.FAST.format(
                columns="j.id",
                extra=(
                    f"AND {_AVAILABLE} AND EXISTS (SELECT 1 FROM application_answers a "
                    "WHERE a.user_id = %(uid)s AND a.job_id = j.id AND a.draft IS NULL)"
                ),
            ),
            {"uid": user_id},
        )
    ]
    return db.query(
        """
        SELECT a.job_id, a.key, a.question, j.url, j.company, j.title
        FROM application_answers a JOIN jobs j ON j.id = a.job_id
        WHERE a.user_id = %s AND a.job_id = ANY(%s) AND a.draft IS NULL
        ORDER BY j.created_at DESC, a.id LIMIT %s
        """,
        (user_id, on_board, cap),
    )
