"""What an anonymous visitor to a public list can tell the administrator.

A note about the list as a whole is a `job_list_feedback` row. A report about
one posting on it is a `reports` row with no person and the list named instead,
so it lands in the posting queue the administrator already works and can be
answered with the same actions. Neither is a verdict: an anonymous report never
queues a recheck, because the fleet's spend would then be set by whoever
submits the form. The administrator reads it and acts.

Nothing here authenticates, and nothing here may: any authenticated request
provisions a user row. The only identity a row carries is the optional
`contact` the visitor typed.
"""

from __future__ import annotations

import datetime
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from api import db, reports
from api.problem import refuse
from api.routers.public_job_lists import require_public_lists

router = APIRouter(
    prefix="/public/job-lists",
    tags=["public-job-lists"],
    dependencies=[Depends(require_public_lists)],
)

# What one hand-written note runs to with room to spare; a longer body is a
# paste, and the request is refused rather than the text cut.
MESSAGE_MAX = 4000
# RFC 5321's limit on a forward path, which is the longest address a reply
# could be sent to.
CONTACT_MAX = 254
_ADDRESS = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _contact(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    address = value.strip()
    if not _ADDRESS.fullmatch(address):
        raise ValueError("contact must be an email address")
    return address


class ListFeedback(BaseModel):
    message: str = Field(max_length=MESSAGE_MAX)
    contact: str | None = Field(default=None, max_length=CONTACT_MAX)

    @field_validator("message")
    @classmethod
    def _message_says_something(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be empty")
        return value.strip()

    _check_contact = field_validator("contact")(_contact)


class PublicJobReport(BaseModel):
    kind: str
    message: str = Field(default="", max_length=MESSAGE_MAX)
    contact: str | None = Field(default=None, max_length=CONTACT_MAX)

    _check_contact = field_validator("contact")(_contact)


class FeedbackReceived(BaseModel):
    """No id: the report ids are one sequence with people's own reports, so
    handing one to an anonymous caller would tell them how many are filed."""

    created_at: datetime.datetime


def _published_board(slug: str) -> int:
    row = db.query_one("SELECT id FROM managed_boards WHERE slug = %s AND published", (slug,))
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown job list")
    return row["id"]


@router.post("/{slug}/feedback")
def leave_list_feedback(slug: str, body: ListFeedback) -> FeedbackReceived:
    board_id = _published_board(slug)
    received = reports.leave_list_feedback(board_id, body.message, body.contact)
    return FeedbackReceived(created_at=received)


@router.post("/{slug}/jobs/{job_id}/report")
def report_public_job(slug: str, job_id: int, body: PublicJobReport) -> FeedbackReceived:
    kinds = {k.kind: k for k in reports.public_report_kinds()}
    kind = kinds.get(body.kind)
    if kind is None:
        raise refuse(400, "INVALID_KIND", f"kind must be one of {sorted(kinds)}")
    if kind.message_required and not body.message.strip():
        raise refuse(400, "MESSAGE_REQUIRED", "say what is wrong with this posting")
    board = db.query_one(
        """
        SELECT b.id FROM managed_board_jobs mj
        JOIN managed_boards b ON b.id = mj.managed_board_id AND b.published
        WHERE b.slug = %s AND mj.job_id = %s
        """,
        (slug, job_id),
    )
    if board is None:
        raise refuse(404, "NOT_FOUND", "unknown job")
    received = reports.report_listed_posting(
        board["id"], job_id, kind=body.kind, message=body.message.strip(), contact=body.contact
    )
    return FeedbackReceived(created_at=received)
