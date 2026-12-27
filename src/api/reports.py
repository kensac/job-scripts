"""Reports about postings and notes about public lists: the one writer of
`reports` and `job_list_feedback`.

A person reports a posting on their board (`file_report`); an anonymous
visitor to a public list reports one of its postings or leaves a note about
the list (`report_listed_posting`, `leave_list_feedback`), admitted only
while the hour's anonymous intake is under the administrator's limit. An
administrator answers each (`resolve_report`, `resolve_list_feedback`). The
report kinds and their labels are one copy here, for the board's report
modal, the public form and the admin queue.
"""

import datetime
from typing import Any

from pydantic import BaseModel, JsonValue

from api import db, queue
from api.config_keys.access import PUBLIC_FEEDBACK_HOURLY_LIMIT
from api.problem import refuse


class ReportKind(BaseModel):
    kind: str
    label: str


REPORT_KINDS = ("stale", "wrong_data", "closed", "other")
_REPORT_LABELS = {
    "stale": "Posting is stale",
    "wrong_data": "Details are wrong",
    "closed": "Posting is closed",
    "other": "Something else",
}


class PublicReportKind(ReportKind):
    """A kind as the public report form offers it. `message_required` is
    whether a visitor must say more: an anonymous report carries no
    corrections and no one to ask, so a kind whose meaning is not
    self-contained is useless without words."""

    message_required: bool


# A visitor's report of these says everything by its kind alone.
_SELF_CONTAINED = frozenset({"stale", "closed"})


def public_report_kinds() -> list[PublicReportKind]:
    return [
        PublicReportKind(kind=k.kind, label=k.label, message_required=k.kind not in _SELF_CONTAINED)
        for k in report_kinds()
    ]


def report_kinds() -> list[ReportKind]:
    """The kinds a report can carry, with the label the form shows; one copy,
    served to the board's report modal and the admin reports page."""
    return [ReportKind(kind=kind, label=_REPORT_LABELS[kind]) for kind in REPORT_KINDS]


def request_recheck(job: dict) -> None:
    """Ask the fleet to re-verify one posting because a person doubts its verdict.

    closed and clearance verdicts live in ai_queries with no user column and
    every board reads the latest row per (url, check_type), so a person's own
    model run (possibly a personal key at any base_url) must never write one.
    A person's claim is a reason to look again, not a verdict: this queues the
    single-chunk re-verification the daily sweep runs, on the fleet's model
    and fetcher. Forced, because the standing answer is what is in doubt and
    an unforced chunk skips a posting checked in the last day. One per url per
    UTC day, so repeating the claim costs nothing and the fleet's spend is
    bounded by distinct postings.
    """
    day = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    queue.enqueue(
        "reverify_chunk",
        {
            "parent_id": None,
            "rows": [{"url": job["url"], "company": job["company"], "title": job["title"]}],
            "force": True,
        },
        dedupe_key=f"recheck:{day}:{job['url']}",
    )


def file_report(
    user_id: int,
    job: dict,
    *,
    kind: str,
    message: str,
    corrections: dict[str, JsonValue] | None,
) -> dict[str, Any]:
    """Record a person's report about a posting on their board, and ask the
    fleet to look again when they say it is closed. `job` is the posting's
    id, url, company and title. Returns the report's id, status and
    created_at."""
    row = db.query_one(
        """
        INSERT INTO reports (user_id, job_id, kind, message, corrections)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, status, created_at
        """,
        (
            user_id,
            job["id"],
            kind,
            message,
            db.jsonb(corrections) if corrections is not None else None,
        ),
    )
    assert row is not None  # an insert with RETURNING always yields its row
    if kind == "closed":
        request_recheck(job)
    return row


def resolve_report(report_id: int, action: str, note: str) -> dict[str, Any] | None:
    """An administrator's answer to an open report, `resolved` or `dismissed`.
    Only an open report takes one, as with `resolve_list_feedback`. Returns
    its id and status, or None when no open report has this id."""
    return db.query_one(
        "UPDATE reports SET status = %s, resolution_note = %s, resolved_at = now() "
        "WHERE id = %s AND status = 'open' RETURNING id, status",
        (action, note or None, report_id),
    )


# One key for every anonymous intake, so two requests cannot both read the
# count below the limit and both insert.
_INTAKE_LOCK = "public-job-list-feedback-intake"

_HOUR_COUNT = """
SELECT (SELECT count(*) FROM job_list_feedback
        WHERE created_at > now() - interval '1 hour')
     + (SELECT count(*) FROM reports
        WHERE user_id IS NULL AND created_at > now() - interval '1 hour') AS n
"""


def _refuse_past(limit: int) -> None:
    if limit == 0:
        raise refuse(503, "FEEDBACK_CLOSED", "feedback is not being accepted right now")
    row = db.query_one(_HOUR_COUNT)
    assert row is not None  # an aggregate with no GROUP BY is one row
    if row["n"] >= limit:
        raise refuse(
            429, "FEEDBACK_BUSY", "too much feedback arrived in the last hour; try again later"
        )


def _admit() -> None:
    """Refuse when the hour's anonymous intake, across every list, is at the
    administrator's limit. Call inside the transaction that inserts.

    The first check takes no lock, so a flood past the limit is refused
    without queueing on it or holding a connection while it waits. Only a
    request that would be admitted takes the lock and counts again, so two
    cannot both pass at the limit; the lock is held until the insert commits.
    """
    limit = PUBLIC_FEEDBACK_HOURLY_LIMIT.read()
    _refuse_past(limit)
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (_INTAKE_LOCK,))
    _refuse_past(limit)


def leave_list_feedback(board_id: int, message: str, contact: str | None) -> datetime.datetime:
    """Record an anonymous note about a published list, once the hour's
    intake admits it. Returns when it was received."""
    with db.transaction():
        _admit()
        row = db.query_one(
            "INSERT INTO job_list_feedback (managed_board_id, message, contact) "
            "VALUES (%s, %s, %s) RETURNING created_at",
            (board_id, message, contact),
        )
    assert row is not None  # an insert with RETURNING always yields its row
    return row["created_at"]


def report_listed_posting(
    board_id: int, job_id: int, *, kind: str, message: str, contact: str | None
) -> datetime.datetime:
    """Record an anonymous report about a posting on a published list, once
    the hour's intake admits it. It names the list instead of a person and
    never queues a recheck: the fleet's spend would then be set by whoever
    submits the form. Returns when it was received."""
    with db.transaction():
        _admit()
        row = db.query_one(
            "INSERT INTO reports (managed_board_id, job_id, kind, message, contact) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING created_at",
            (board_id, job_id, kind, message, contact),
        )
    assert row is not None  # an insert with RETURNING always yields its row
    return row["created_at"]


def resolve_list_feedback(feedback_id: int, action: str, note: str) -> dict[str, Any] | None:
    """An administrator's answer to an open note, `resolved` or `dismissed`.
    Only an open note takes one, so a second answer (a double click, another
    administrator on a stale inbox) cannot overwrite the first. Returns its id
    and status, or None when no open note has this id."""
    return db.query_one(
        "UPDATE job_list_feedback SET status = %s, resolution_note = %s, resolved_at = now() "
        "WHERE id = %s AND status = 'open' RETURNING id, status",
        (action, note or None, feedback_id),
    )
