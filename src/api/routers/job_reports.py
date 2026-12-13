"""Reports a person files about a catalog posting."""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import reports
from api.auth import require_user
from api.board.access import require_visible_job
from api.identity import AuthedUser
from api.problem import refuse

router = APIRouter()


class JobReport(BaseModel):
    kind: str
    message: str = ""
    corrections: dict | None = None


class ReportFiled(BaseModel):
    id: int
    status: str
    created_at: datetime.datetime


@router.post("/user/jobs/{job_id}/report")
def report_job(
    job_id: int, body: JobReport, user: AuthedUser = Depends(require_user)
) -> ReportFiled:
    if body.kind not in reports.REPORT_KINDS:
        raise refuse(400, "INVALID_KIND", f"kind must be one of {reports.REPORT_KINDS}")
    job = require_visible_job(user, job_id, "j.id, j.url, j.company, j.title")
    return ReportFiled(
        **reports.file_report(
            user.id, job, kind=body.kind, message=body.message, corrections=body.corrections
        )
    )
