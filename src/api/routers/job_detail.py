"""The read model behind one board row."""

from __future__ import annotations

import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import clearance_check, db, signals
from api.auth import require_user
from api.board.access import require_visible_job
from api.identity import AuthedUser
from api.mail import applications
from api.mail import pipeline as mail_pipeline
from api.mail.pipeline import ApplicationState
from core import catalog, page_fetches, verdict_reads
from core.derivations.compensation import CompBasis, CompPeriod
from core.verdict_reads import Openness

router = APIRouter()
Verdict = Literal["passed", "rejected"]


class JobFacts(BaseModel):
    """The posting behind one board row. Wider than `BoardRow` where the
    detail view needs it and narrower where the list does."""

    id: int
    url: str
    raw_url: str | None
    company: str | None
    title: str | None
    locations: list[str]
    terms: list[str]
    source: str
    active: bool
    date_posted: datetime.datetime | None
    comp_min: float | None
    comp_max: float | None
    comp_text: str | None
    comp_currency: str | None
    comp_period: CompPeriod | None
    comp_basis: CompBasis | None
    created_at: datetime.datetime
    closed_verdict: Openness | None


class OwnRow(BaseModel):
    """This person's own row, which is null when they have never touched the
    posting. A board row is a grant as well as a record, so absence is a real
    answer rather than an empty one."""

    status: str | None
    date_applied: datetime.date | None
    notes: str | None
    size: str | None
    recruiter: str | None
    connection1: str | None
    connection2: str | None
    documents: str | None
    hidden: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime


class StatusChange(BaseModel):
    old_status: str | None
    new_status: str | None
    created_at: datetime.datetime


class CheckVerdict(BaseModel):
    """The latest verdict for one posting check."""

    check_type: str
    status: Verdict
    reason: str | None
    model: str | None
    created_at: datetime.datetime


class FilterVerdictRow(BaseModel):
    """One of this person's filters, and how it last judged this posting.
    Everything but the filter itself is null when it has never run on it."""

    name: str
    enabled: bool
    status: Verdict | None
    reason: str | None
    model: str | None
    created_at: datetime.datetime | None


class JobDetail(BaseModel):
    """Everything behind one board row: the posting, the content that was
    judged, this person's own row and its history, and why the checks and
    filters let it through."""

    job: JobFacts
    signals: signals.Signals
    row: OwnRow | None
    history: list[StatusChange]
    content: str | None
    content_fetched_at: datetime.datetime | None
    # The closed check, and the clearance check where the instance applies it
    # (api.clearance_check); otherwise that verdict is absent, not a pass.
    checks: list[CheckVerdict]
    filter_verdicts: list[FilterVerdictRow]
    # The person's application to this posting (one at most: applications
    # are unique per person and posting) and the stage its mail puts it at,
    # so the posting leads to where it stands. A dismissed one is none.
    application: ApplicationState | None


def _application(user_id: int, job_id: int) -> ApplicationState | None:
    row = db.query_one(
        "SELECT id FROM applications WHERE user_id = %s AND job_id = %s AND dismissed_at IS NULL",
        (user_id, job_id),
    )
    return mail_pipeline.state_of(row["id"]) if row else None


@router.get("/user/jobs/{job_id}/detail")
def job_detail(job_id: int, user: AuthedUser = Depends(require_user)) -> JobDetail:
    """Everything behind one board row: cached posting content, the user's own
    row + status history, and why the AI let it through (per-filter verdicts
    plus the closed/clearance checks)."""
    job = require_visible_job(
        user,
        job_id,
        "j.id, j.url, j.raw_url, j.company, j.title, j.locations, j.terms, j.source, "
        f"{catalog.IS_AVAILABLE.format(job='j')} AS active, j.date_posted, pay.comp_min, pay.comp_max, pay.comp_text, pay.comp_currency, "
        "pay.comp_period, pay.comp_basis, "
        "j.created_at, "
        f"{verdict_reads.closed_verdict('j.url')} AS closed_verdict",
    )
    content_row = db.query_one(
        "SELECT input_content, content_ref, created_at FROM page_texts "
        "WHERE url = %s ORDER BY id DESC LIMIT 1",
        (job["url"],),
    )
    if content_row:
        [content_row] = page_fetches.resolve([content_row])
    checks = db.query_as(
        CheckVerdict,
        verdict_reads.latest_per(
            "check_type",
            "check_type, status, reason, model, created_at",
            # Literals, not a bound array: the partial latest-verdict index
            # is over these two checks, and a generic plan cannot prove a
            # bound array lies inside it.
            "url = %(url)s AND check_type IN ("
            + ("'closed', 'clearance'" if clearance_check.enabled() else "'closed'")
            + ")",
        ),
        {"url": job["url"]},
    )
    latest_filter_verdict = verdict_reads.latest(
        "%(url)s", "custom", "status, reason, model, created_at", prompt_hash="f.prompt_hash"
    )
    filter_verdicts = db.query_as(
        FilterVerdictRow,
        f"""
        SELECT f.name, f.enabled, v.status, v.reason, v.model, v.created_at
        FROM user_filters f
        LEFT JOIN LATERAL ({latest_filter_verdict}) v ON TRUE
        WHERE f.user_id = %(uid)s ORDER BY f.id
        """,
        {"url": job["url"], "uid": user.id},
    )
    return JobDetail(
        job=JobFacts(**job),
        # Every signal is optional and absence means it does not exist, never a
        # zero and never something for the caller to re-derive.
        signals=signals.signals_for(job),
        row=db.query_one_as(
            OwnRow,
            f"SELECT uj.status, {applications.applied_on('uj')} AS date_applied, uj.notes, "
            "uj.size, uj.recruiter, uj.connection1, uj.connection2, uj.documents, uj.hidden, "
            "uj.created_at, uj.updated_at "
            "FROM user_jobs uj WHERE uj.user_id = %s AND uj.job_id = %s",
            (user.id, job_id),
        ),
        history=db.query_as(
            StatusChange,
            "SELECT old_status, new_status, created_at FROM user_job_history "
            "WHERE user_id = %s AND job_id = %s ORDER BY id",
            (user.id, job_id),
        ),
        content=(content_row or {}).get("input_content"),
        content_fetched_at=(content_row or {}).get("created_at"),
        checks=checks,
        filter_verdicts=filter_verdicts,
        application=_application(user.id, job_id),
    )
