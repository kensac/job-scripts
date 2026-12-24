"""Application fill ledger, captured page reports, and coverage summary."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db
from api.apply import report_storage, submissions
from api.apply.rules import normalize
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import SIZE_REFUSALS, refuse
from api.routers.apply_routes.events import record_apply_event
from api.routers.apply_routes.models import (
    ApplyReport,
    Fill,
    FillList,
    LabelCount,
    ProblemReport,
    ProblemReportDetail,
    ReportCreated,
    ReportList,
)

router = APIRouter()


class PageReport(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    note: str = Field(default="", max_length=4000)
    page: dict[str, Any]


MAX_REPORT_BYTES = 2_000_000


@router.post("/user/apply/reports", status_code=201, responses=SIZE_REFUSALS)
def create_report(body: PageReport, user: AuthedUser = Depends(require_user)) -> ReportCreated:
    """Accept reports from older extensions that send one JSON request."""
    if len(json.dumps(body.page).encode("utf-8")) > MAX_REPORT_BYTES:
        raise refuse(413, "REPORT_TOO_LARGE", "the page capture is over 2 MB")
    note = body.note.strip()
    report = ReportCreated(**report_storage.store_page(user.id, body.url, note, body.page))
    record_apply_event(
        "apply_page_reported", user, host=urlsplit(body.url).netloc, has_note=bool(note)
    )
    return report


@router.get("/user/apply/reports")
def list_reports(limit: int = 50, user: AuthedUser = Depends(require_user)) -> ReportList:
    return ReportList(
        reports=db.query_as(
            ProblemReport,
            "SELECT r.id, r.url, r.host, r.note, r.created_at, "
            "u.title AS title, u.field_count AS fields "
            "FROM application_reports r LEFT JOIN application_report_uploads u ON u.report_id = r.id "
            "WHERE r.user_id = %s ORDER BY r.created_at DESC LIMIT %s",
            (user.id, max(1, min(limit, 500))),
        )
    )


@router.get("/user/apply/reports/{report_id}")
def get_report(report_id: int, user: AuthedUser = Depends(require_user)) -> ProblemReportDetail:
    row = db.query_one_as(
        ProblemReportDetail,
        "SELECT r.id, r.url, r.host, r.note, NULL::jsonb AS page, r.created_at, u.chunk_count "
        "FROM application_reports r LEFT JOIN application_report_uploads u ON u.report_id = r.id "
        "WHERE r.id = %s AND r.user_id = %s",
        (report_id, user.id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown report")
    return row


@router.get("/user/apply/fills")
def list_fills(limit: int = 50, user: AuthedUser = Depends(require_user)) -> FillList:
    return FillList(
        fills=db.query_as(
            Fill,
            "SELECT f.id, f.job_id, f.url, f.host, f.created_at, f.submitted_at, f.superseded_by, "
            "j.company, j.title, jsonb_array_length(f.fields) AS fields "
            "FROM application_fills f LEFT JOIN jobs j ON j.id = f.job_id "
            "WHERE f.user_id = %s ORDER BY f.created_at DESC LIMIT %s",
            (user.id, max(1, min(limit, 500))),
        )
    )


@router.get("/user/apply/report")
def report(user: AuthedUser = Depends(require_user)) -> ApplyReport:
    """How the ladder is doing on the forms this person submitted or
    clicked submit on: fields by rung, how many the person changed, and the
    labels most often left blank or corrected. The blank list is the
    backlog: each label on it is a rule to add or a fact the profile is
    missing. A form the site never confirmed counts here, since what the
    person typed on it is as much their answer (submissions.observe), but
    not in forms_submitted."""
    rows = db.query(
        """
        SELECT e.value AS entry
        FROM application_fills f, jsonb_array_elements(f.fields) e
        WHERE f.user_id = %s
          AND (f.submitted_at IS NOT NULL OR jsonb_path_exists(f.fields, '$[*].final'))
        """,
        (user.id,),
    )
    entries = [r["entry"] for r in rows]
    # Decided again on read, not taken from the stored flag: a resume field
    # submitted before the comparison knew file names says changed.
    names = submissions.resume_names(user.id, entries)
    by_rung: dict[str, int] = {}
    blank: dict[str, int] = {}
    corrected: dict[str, int] = {}
    unchanged = 0
    for entry in entries:
        rung = entry.get("rung") or ""
        by_rung[rung or "blank"] = by_rung.get(rung or "blank", 0) + 1
        norm = normalize(entry.get("label") or "")
        was_changed = submissions.changed(entry, names)
        if not rung:
            blank[norm] = blank.get(norm, 0) + 1
        elif was_changed:
            corrected[norm] = corrected.get(norm, 0) + 1
        elif was_changed is False:
            unchanged += 1
        # None is a field whose final the submit never read, or a resume
        # whose file name cannot be found: neither corrected nor unchanged.

    def top(counts: dict[str, int]) -> list[LabelCount]:
        ranked = sorted(counts.items(), key=lambda kv: -kv[1])[:25]
        return [LabelCount(label=k, count=v) for k, v in ranked]

    submitted = db.query_one(
        "SELECT count(*) AS n FROM application_fills WHERE user_id = %s AND submitted_at IS NOT NULL",
        (user.id,),
    )
    return ApplyReport(
        forms_submitted=(submitted or {}).get("n", 0),
        fields=len(rows),
        filled_unchanged=unchanged,
        by_rung=by_rung,
        most_often_blank=top(blank),
        most_often_corrected=top(corrected),
    )
