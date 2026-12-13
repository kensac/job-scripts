"""One visible job's form questions, drafts, edits and refinements."""

from __future__ import annotations

import datetime
import hashlib
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db, task_admission
from api.ai import access as ai_access
from api.ai import live_calls
from api.apply import drafting as drafts
from api.apply import writes as application_writes
from api.auth import require_user
from api.board.access import require_visible_job
from api.budget import booking
from api.identity import AuthedUser
from api.models import Ok
from api.problem import AI_REFUSALS, refuse
from api.routers.application_resumes import ResumeRef
from core.answers import DEFAULT_STYLE
from core.fetching import forms
from core.fetching.hosts import hostname
from core.page_fetches import get_content

router = APIRouter()


class JobRef(BaseModel):
    id: int
    url: str
    company: str | None
    title: str | None


class Answer(BaseModel):
    """An answer as stored. `turns` is the back-and-forth, oldest first:
    the person's edits and instructions and the model's rewrites, each with a
    role, a kind and a time."""

    key: str
    question: str
    source: str
    required: bool
    draft: str | None
    turns: list[dict[str, Any]]
    model: str | None
    updated_at: datetime.datetime | None


class Question(Answer):
    """An answer as the application view shows it. A question the form
    carries but nobody has drafted yet has no row, so every field but the
    question itself is empty, and `multiline` says whether the box wants
    prose."""

    multiline: bool


class AnswerRevision(Answer):
    """An answer plus the counter the refinement holds it against, so a
    rewrite that lands after the person edited the box is refused rather than
    silently overwriting them."""

    draft_revision: int


class FormState(BaseModel):
    """Whether this job's form could be read, and what came back. `questions`
    is a count, because the questions themselves are merged into the answers
    above rather than listed twice."""

    supported: bool
    host: str
    fetched_at: datetime.datetime | None
    error: str | None
    questions: int


class Application(BaseModel):
    job: JobRef
    form: FormState
    questions: list[Question]
    task: task_admission.InFlight | None
    resumes: list[ResumeRef]
    writing_style: str | None
    default_style: str


class DraftsQueued(BaseModel):
    task_id: int | None


def _visible_job(user: AuthedUser, job_id: int) -> dict[str, Any]:
    return require_visible_job(user, job_id, "j.id, j.url, j.company, j.title")


def _stored_answers(user_id: int, job_id: int) -> list[Answer]:
    return db.query_as(
        Answer,
        f"SELECT {application_writes.ANSWER_COLUMNS} FROM application_answers "
        "WHERE user_id = %s AND job_id = %s ORDER BY id",
        (user_id, job_id),
    )


@router.get("/user/jobs/{job_id}/application")
def get_application(job_id: int, user: AuthedUser = Depends(require_user)) -> Application:
    """The form as read (or why it could not be), every question with its
    draft and its back-and-forth, and what the drafts would be written from."""
    job = _visible_job(user, job_id)
    form = db.query_one(
        "SELECT questions, error, fetched_at FROM application_forms WHERE url = %s",
        (job["url"],),
    )
    asked = (form or {}).get("questions") or []
    # Whether the box wants prose. A one-line box (a URL, a salary) is a
    # field to fill, not an answer to draft; the view renders it as one and
    # the task drafts it only when asked for by key. A pasted question is
    # prose by definition, which is what the default says.
    multiline = {q["key"]: q.get("kind") == "long" for q in asked}
    questions = {
        a.key: Question(**a.model_dump(), multiline=multiline.get(a.key, True))
        for a in _stored_answers(user.id, job_id)
    }
    # Questions the form carries that this person has no row for yet, so the
    # page shows the form before the first draft is asked for.
    for q in asked:
        questions.setdefault(
            q["key"],
            Question(
                key=q["key"],
                question=q["label"],
                source="form",
                required=bool(q.get("required")),
                draft=None,
                turns=[],
                model=None,
                updated_at=None,
                multiline=multiline.get(q["key"], True),
            ),
        )
    return Application(
        job=JobRef(**job),
        form=FormState(
            supported=forms.supported(job["url"]),
            host=hostname(job["url"]),
            fetched_at=(form or {}).get("fetched_at"),
            error=(form or {}).get("error"),
            questions=len(asked),
        ),
        questions=list(questions.values()),
        task=task_admission.in_flight("application_draft", {"user_id": user.id, "job_id": job_id}),
        resumes=db.query_as(
            ResumeRef,
            "SELECT id, name FROM user_resumes WHERE user_id = %s ORDER BY updated_at DESC",
            (user.id,),
        ),
        writing_style=drafts.writing_style(user.id),
        default_style=DEFAULT_STYLE,
    )


class QuestionAdd(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    required: bool = False


@router.post("/user/jobs/{job_id}/application/questions", status_code=201)
def add_question(
    job_id: int, body: QuestionAdd, user: AuthedUser = Depends(require_user)
) -> Answer:
    """A question pasted in from a form this code cannot read. Keyed by its
    text, so pasting the same question twice is one row."""
    _visible_job(user, job_id)
    text = " ".join(body.question.split())
    key = "m" + hashlib.sha1(text.lower().encode()).hexdigest()[:10]  # noqa: S324 - a key, not a secret
    return Answer(
        **application_writes.add_pasted_question(user.id, job_id, key, text, body.required)
    )


@router.delete("/user/jobs/{job_id}/application/questions/{key}")
def delete_question(job_id: int, key: str, user: AuthedUser = Depends(require_user)) -> Ok:
    _visible_job(user, job_id)
    if not application_writes.delete_pasted_question(user.id, job_id, key):
        raise refuse(404, "NOT_FOUND", "no pasted question with that key")
    return Ok()


class DraftRequest(BaseModel):
    resume_id: int | None = None
    keys: list[str] | None = Field(default=None, max_length=100)
    refresh: bool = False


@router.post("/user/jobs/{job_id}/application/draft", status_code=202, responses=AI_REFUSALS)
def request_drafts(
    job_id: int, body: DraftRequest, user: AuthedUser = Depends(require_user)
) -> DraftsQueued:
    """Queues the drafts. The task reads the form if it has not been read,
    then writes one draft per question, batched at half price where the
    person's key allows it."""
    _visible_job(user, job_id)
    if body.resume_id is not None:
        if not db.query_one(
            "SELECT 1 FROM user_resumes WHERE id = %s AND user_id = %s",
            (body.resume_id, user.id),
        ):
            raise refuse(404, "NOT_FOUND", "unknown resume")
    elif not db.query_one("SELECT 1 FROM user_resumes WHERE user_id = %s", (user.id,)):
        raise refuse(400, "NO_RESUME", "add a resume under settings first")
    ai_access.require_config(user)
    admission = application_writes.enqueue_drafts(
        user.id, job_id, {"resume_id": body.resume_id, "keys": body.keys, "refresh": body.refresh}
    )
    if admission.conflict:
        raise refuse(
            409,
            "IN_PROGRESS",
            "drafts for this job are already being written",
            task_id=admission.conflict.id,
        )
    return DraftsQueued(task_id=admission.task_id)


class AnswerPut(BaseModel):
    draft: str = Field(max_length=20_000)


@router.put("/user/jobs/{job_id}/application/answers/{key}")
def put_answer(
    job_id: int, key: str, body: AnswerPut, user: AuthedUser = Depends(require_user)
) -> Answer:
    """The person's own edit. Kept as the draft and as a turn, so a later
    refinement starts from what they wrote rather than what the model did.
    An empty draft clears it; the page saves whatever the box holds on blur."""
    _visible_job(user, job_id)
    row = application_writes.record_edit(user.id, job_id, key, body.draft)
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown question")
    return Answer(**row)


class RefineBody(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)
    resume_id: int | None = None


def _form_questions(user_id: int, job_id: int) -> list[str]:
    """Every question on this job's form, so a rewrite knows what the form's
    other boxes ask for."""
    return [
        r["question"]
        for r in db.query(
            "SELECT question FROM application_answers WHERE user_id = %s AND job_id = %s "
            "ORDER BY id",
            (user_id, job_id),
        )
    ]


@router.post("/user/jobs/{job_id}/application/answers/{key}/refine", responses=AI_REFUSALS)
async def refine_answer(
    job_id: int, key: str, body: RefineBody, user: AuthedUser = Depends(require_user)
) -> Answer:
    """One turn of back-and-forth on one draft: the person says what to
    change, the model rewrites from the current draft and the earlier
    requests. Live, on the person's own configured model, like explain."""
    job = _visible_job(user, job_id)
    if not db.query_one(
        "SELECT 1 FROM application_answers WHERE user_id = %s AND job_id = %s AND key = %s",
        (user.id, job_id, key),
    ):
        raise refuse(404, "NOT_FOUND", "unknown question")
    w = drafts.writer(user.id, body.resume_id)
    if w is None:
        raise refuse(400, "NO_RESUME", "add a resume under settings first")
    cfg = ai_access.require_config(user)
    instructed = application_writes.record_instruction(user.id, job_id, key, body.instruction)
    if instructed is None:
        raise refuse(404, "NOT_FOUND", "unknown question")
    held = AnswerRevision(**instructed)
    with booking.record_parse_failures(user.id, cfg.key_source, drafts.PURPOSE, cfg.model):
        parsed, usage = await live_calls.parse(
            cfg,
            w.instructions,
            drafts.draft_input(
                {
                    "question": held.question,
                    "company": job["company"],
                    "title": job["title"],
                    "posting": get_content(job["url"]) or "",
                    "required": held.required,
                    "siblings": _form_questions(user.id, job_id),
                },
                draft=held.draft,
                turns=held.turns[:-1],
                instruction=body.instruction,
            ),
            drafts.Draft,
        )
    booking.record_tokens(user.id, cfg.key_source, drafts.PURPOSE, cfg.model, usage)
    answer = drafts.answer_text(parsed) if parsed is not None else ""
    if parsed is None or (not answer and parsed.answer.strip()):
        # A reply about its evidence rather than a rewrite keeps their draft.
        raise refuse(502, "NO_ANSWER", "the model returned no usable answer; try again")
    updated = application_writes.record_refinement(
        user.id, job_id, key, answer, cfg.model, held.draft_revision
    )
    if updated is None:
        raise refuse(
            409, "ANSWER_CHANGED", "the answer changed while refining; your newer answer was kept"
        )
    return Answer(**updated)
