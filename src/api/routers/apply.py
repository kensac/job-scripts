"""The extension's side of assisted apply: the profile, the answer bank,
resolving a form, recording what was submitted, and the report that says
what to improve next. api.apply holds the resolving and writes every
row."""

from __future__ import annotations

import datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db, events, job_imports, ssrf
from api.apply import fill_answers, submissions
from api.apply.fields import Field_
from api.apply.profile import load_profile
from api.apply.resolver import resolve
from api.auth import require_user
from api.board.person_state import touchable_job_ids, write_board_row
from api.identity import AuthedUser
from api.models import Ok
from api.problem import refuse
from api.routers.apply_routes import (
    background,
    extension,
    profile,
    queue,
    report_uploads,
    reports,
    suggestions,
)
from api.routers.apply_routes.events import record_apply_event
from api.routers.apply_routes.models import ResolvedForm, Submitted
from api.routers.apply_routes.profile import default_resume
from core.fetching.ats import resolvers
from core.fetching.forms import posting_candidates
from core.fetching.urls import normalize_url

router = APIRouter()

SUBMITTED_STATUS = "Application Submitted"


class TrackedFill(BaseModel):
    job_id: int
    url: str


@router.post("/user/apply/fills/{fill_id}/track")
def track_fill(fill_id: int, user: AuthedUser = Depends(require_user)) -> TrackedFill:
    fill = db.query_one(
        "SELECT url FROM application_fills WHERE id = %s AND user_id = %s",
        (fill_id, user.id),
    )
    if not fill:
        raise refuse(404, "NOT_FOUND", "unknown fill")
    url = resolvers.canonicalize(fill["url"]) or normalize_url(fill["url"])
    error = ssrf.validate_public_url(url)
    if error:
        raise refuse(422, "INVALID_URL", error)
    saved = fill_answers.link_posting(
        user.id,
        fill_id,
        url,
        lambda posting_url: job_imports.save_posting(user.id, posting_url, fill["url"]),
    )
    job_imports.publish_saved(user.id, saved)
    return TrackedFill(job_id=saved["job_id"], url=saved["url"])


class ResolveBody(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    # The page the form was opened from (the tab's referrer, or where the
    # reader started before in-page routing moved to the form), for a form
    # url that does not name its posting.
    opened_from: str | None = Field(default=None, max_length=2000)
    fields: list[Field_] = Field(max_length=300)
    # Which page of a multi-page form this is; the ledger keeps one fill per
    # page so a Workday application is several rows on one url.
    step: int = Field(default=0, ge=0, le=50)
    # An open fill to add these fields to: a form reveals fields as it is
    # filled (the EEO race question appears once Hispanic/Latino is
    # answered), and they belong on the same ledger row.
    fill_id: int | None = None
    resume_open: bool = False


@router.post("/user/apply/resolve")
def resolve_form(body: ResolveBody, user: AuthedUser = Depends(require_user)) -> ResolvedForm:
    """What goes in each field. Opens a fill in the ledger; the extension
    closes it with /submitted once the person has clicked submit."""
    # Exclude another person's private upload at this url so a fill cannot
    # attach to it or create a board row for it on submit.
    candidates = posting_candidates(body.url, body.opened_from)
    job = db.query_one(
        "SELECT id FROM jobs WHERE url = ANY(%s) "
        "AND id NOT IN (SELECT job_id FROM posting_uploads WHERE uploaded_by <> %s) "
        "ORDER BY array_position(%s, url) LIMIT 1",
        (candidates, user.id, candidates),
    )
    job_id = job["id"] if job else None
    fields = resolve(user.id, job_id, body.fields)
    fill_id, reused_fill = fill_answers.open_fill(
        user.id, body.url, job_id, fields, fill_id=body.fill_id, resume_open=body.resume_open
    )
    profile = load_profile(user.id)
    resume = default_resume(user.id, profile)
    record_apply_event(
        "apply_form_resolved",
        user,
        host=urlsplit(body.url).netloc,
        matched_job=job_id is not None,
        fields=len(fields),
        filled=sum(1 for f in fields if f.value not in (None, "")),
        reused_fill=reused_fill,
        has_resume=resume is not None,
    )
    return ResolvedForm(
        fill_id=fill_id,
        job_id=job_id,
        fields=fields,
        resume=resume,
        profile=profile.model_dump(exclude={"default_resume_id", "notes"}),
    )


class SubmittedField(BaseModel):
    key: str = Field(max_length=300)
    final: str | None = Field(default=None, max_length=20000)
    remember: bool = False


class SubmittedBody(BaseModel):
    fields: list[SubmittedField] = Field(max_length=300)


def _put_on_board(user_id: int, job_id: int) -> bool:
    """Mark a submitted posting on the person's board, unpublished, when it
    is one they may touch."""
    # Re-check visibility so an older fill naming another person's private
    # upload cannot create a board row on submit.
    if job_id not in touchable_job_ids(user_id, [job_id]):
        return False
    write_board_row(user_id, job_id, {"status": SUBMITTED_STATUS}, publish=False)
    return True


def _finals(body: SubmittedBody) -> dict[str, submissions.Final]:
    return {f.key: submissions.Final(f.final, f.remember) for f in body.fields}


@router.post("/user/apply/fills/{fill_id}/attempted")
def fill_attempted(
    fill_id: int, body: SubmittedBody, user: AuthedUser = Depends(require_user)
) -> Ok:
    """The person clicked submit and the site has not confirmed it yet.
    Every field's final value goes on the ledger and the bank learns what
    they asked to remember; the board does not change until /submitted."""
    submissions.observe(user.id, fill_id, _finals(body))
    return Ok()


@router.post("/user/apply/fills/{fill_id}/submitted")
def fill_submitted(
    fill_id: int, body: SubmittedBody, user: AuthedUser = Depends(require_user)
) -> Submitted:
    """The person clicked submit. Every field's final value goes on the
    ledger beside what was filled; a field they asked to remember goes in
    the bank; the board row flips to submitted."""
    submission = submissions.submit(
        user.id,
        fill_id,
        _finals(body),
        put_on_board=lambda job_id: _put_on_board(user.id, job_id),
    )
    if not submission.recorded:
        return Submitted(job_id=submission.job_id, fields=submission.fields)
    if submission.board_job_id is not None:
        events.publish_board_row(user.id, submission.board_job_id)
    record_apply_event(
        "apply_form_submitted",
        user,
        matched_job=submission.job_id is not None,
        fields=len(submission.fields),
        changed=sum(1 for f in submission.fields if f["changed"]),
    )
    return Submitted(job_id=submission.job_id, fields=submission.fields)


class FillAnswerEdit(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    revision: int = Field(ge=0)
    value: str = Field(max_length=20000)
    feedback: str = Field(default="", max_length=4000)


class FillAnswerApproval(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    revision: int = Field(ge=0)


class FillAnswerState(BaseModel):
    id: int
    job_id: int | None
    submitted_at: datetime.datetime | None
    fields: list[dict[str, Any]]


@router.get("/user/apply/fills/{fill_id}")
def get_fill_answers(fill_id: int, user: AuthedUser = Depends(require_user)) -> FillAnswerState:
    return FillAnswerState(**fill_answers.read(user.id, fill_id))


@router.put("/user/apply/fills/{fill_id}/answer")
def edit_fill_answer(
    fill_id: int, body: FillAnswerEdit, user: AuthedUser = Depends(require_user)
) -> FillAnswerState:
    fill_answers.edit(user.id, fill_id, body.key, body.revision, body.value, body.feedback)
    record_apply_event("apply_answer_edited", user, has_feedback=bool(body.feedback))
    return FillAnswerState(**fill_answers.read(user.id, fill_id))


@router.post("/user/apply/fills/{fill_id}/answer/approve")
def approve_fill_answer(
    fill_id: int, body: FillAnswerApproval, user: AuthedUser = Depends(require_user)
) -> FillAnswerState:
    """The person read this field's answer and kept it ("Looks right"). The
    fill is the caller's own (a 404 otherwise); a stale revision is a 409."""
    fill_answers.approve(user.id, fill_id, body.key, body.revision)
    record_apply_event("apply_answer_approved", user)
    return FillAnswerState(**fill_answers.read(user.id, fill_id))


router.include_router(extension.router)
router.include_router(profile.router)
router.include_router(queue.router)
router.include_router(background.router)
router.include_router(suggestions.router)
router.include_router(reports.router)
router.include_router(report_uploads.router)
