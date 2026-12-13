"""`applications` is the one record that a person applied, and this module
is the one place that writes it.

Four provenances, one per way an application comes to exist:

- `tracker`: the board, when a row moves into an applied status
  (`from_board`).
- `apply`: the extension's submit, for a form whose posting is not on the
  board (`from_form`).
- `manual`: a person assigning mail to an employer they have no
  application for (`from_assignment`).
- `email`: the mail matcher, in
  `tasks.mail.matching.derived.seed_from_mail`. That insert is the one write
  outside this module, declared with its reason there: its guard reads the
  anchor message's current match, a mail fact, and this module sits below
  mail. Every later change to an `email` application (its date floor, a
  dismissal) comes back here.

The board and the submit write it in the transaction that records the act,
so there is no sweep that catches up.

Every application names its employer. One linked to a posting takes the
posting's company and title, and a posting still being read (a person's
upload before extraction) has neither yet: the trigger from migration
c3a7e91d5b20 copies them in when the posting learns them, so a linked
application is never left naming less than its posting. One without a
posting is not written at all unless something names the employer.
"""

from __future__ import annotations

import datetime
from typing import Any

from api import db
from api.problem import refuse

# The board statuses that mean an application exists. "No Longer Interested"
# is excluded: it is the status this user assigns to postings they decided
# against, and 634 of them would otherwise become applications never made.
APPLIED_STATUSES = ("Application Submitted", "Follow-up")

TRACKER = "tracker"
APPLY = "apply"
MANUAL = "manual"
EMAIL = "email"

# Only an application mail invented can be dismissed. The others exist because
# the person entered them (the board, a submitted form, an assignment), so no
# mail correction may remove them.
DISMISSIBLE = frozenset({EMAIL})


def owned(application_id: int, user_id: int) -> dict[str, Any]:
    """The caller's own application, or a 404. Another person's is refused the
    same way as a missing one, so the answer says nothing about whether the id
    exists."""
    row = db.query_one(
        "SELECT id, source_provenance, dismissed_at FROM applications "
        "WHERE id = %s AND user_id = %s",
        (application_id, user_id),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "application not found")
    return row


def applied_on(alias: str) -> str:
    """The day a person applied to the posting on board row `alias`, as SQL.

    A tracker application stores its day as that day's UTC midnight
    (from_board), so this is its UTC calendar date. Applications the
    matcher or a submitted form recorded have no posting, so a board row
    only ever finds its own tracker application here."""
    return (
        "(SELECT (a.applied_at AT TIME ZONE 'UTC')::date FROM applications a "
        f"WHERE a.user_id = {alias}.user_id AND a.job_id = {alias}.job_id)"
    )


def board_day(user_id: int, job_id: int) -> datetime.date | None:
    """The applied day on a board row's application; None when there is no
    application or it has no day."""
    row = db.query_one(
        "SELECT (applied_at AT TIME ZONE 'UTC')::date AS day FROM applications "
        "WHERE user_id = %s AND job_id = %s",
        (user_id, job_id),
    )
    return row["day"] if row else None


def clear_board_day(user_id: int, job_id: int) -> None:
    """The person cleared the applied day: the application stays, undated."""
    db.execute(
        "UPDATE applications SET applied_at = NULL, updated_at = now() "
        "WHERE user_id = %s AND job_id = %s AND applied_at IS NOT NULL",
        (user_id, job_id),
    )


def from_board(user_id: int, job_id: int, applied: datetime.date | None, *, set_date: bool) -> int:
    """The application for a board row, created if there is none. With
    set_date the day on an existing application is replaced by `applied`
    (the person edited it); without, an existing one is left as it is.
    Company and title are copied rather than joined at read time because
    `applications.job_id` is ON DELETE SET NULL, and an application that
    loses its posting must not also lose its identity.

    A day is in no recorded timezone; stored as its UTC midnight, as the
    matcher's tracker slack expects (api/mail/match._by_company)."""
    on_conflict = (
        "DO UPDATE SET applied_at = EXCLUDED.applied_at, updated_at = now()"
        if set_date
        else "DO NOTHING"
    )
    row = db.query_one(
        f"""
        WITH created AS (
            INSERT INTO applications (user_id, job_id, company_name, title,
                                      source_provenance, applied_at)
            SELECT %(user)s, j.id, NULLIF(btrim(j.company), ''),
                   NULLIF(btrim(j.title), ''), %(tracker)s,
                   %(applied)s::date::timestamp AT TIME ZONE 'UTC'
            FROM jobs j WHERE j.id = %(job)s
            ON CONFLICT (user_id, job_id) WHERE job_id IS NOT NULL {on_conflict}
            RETURNING id
        )
        SELECT id FROM created
        UNION ALL
        SELECT id FROM applications WHERE user_id = %(user)s AND job_id = %(job)s
        LIMIT 1
        """,
        {"user": user_id, "job": job_id, "tracker": TRACKER, "applied": applied},
    )
    assert row is not None
    return row["id"]


def from_form(user_id: int, board: str | None, submitted_at: datetime.datetime) -> int | None:
    """An application for a submitted form whose posting is not on the board,
    or None when nothing names the employer. `board` is the employer's board
    name from the form url, the best name the submit has; the matcher compares
    names loosely enough that 'stripe' meets 'Stripe, Inc.'.

    A form on a host whose url names no employer (a company's own careers
    site, an iCIMS or Google form the posting lookup did not match) writes
    nothing: a row naming no one is an "Unknown company" the person cannot
    act on. The submitted fill stays on the ledger, and the confirmation
    mail, which names the employer, gives the matcher its application."""
    board = (board or "").strip()
    if not board:
        return None
    row = db.query_one(
        "INSERT INTO applications (user_id, job_id, company_name, source_provenance, "
        "applied_at) VALUES (%s, NULL, %s, %s, %s) RETURNING id",
        (user_id, board, APPLY, submitted_at),
    )
    assert row is not None
    return row["id"]


def from_assignment(
    user_id: int, company: str | None, title: str | None, applied_at: datetime.datetime | None
) -> int | None:
    """A job-less application for a person assigning mail to an employer they
    have no application for, dated by that mail, or None when `company` is
    blank. Never linked to a posting: an email does not get to invent a
    `jobs` row, and mail predating the catalog has none."""
    company = (company or "").strip()
    if not company:
        return None
    row = db.query_one(
        "INSERT INTO applications (user_id, job_id, company_name, title, "
        "source_provenance, applied_at) VALUES (%s, NULL, %s, %s, %s, %s) RETURNING id",
        (user_id, company, (title or "").strip() or None, MANUAL, applied_at),
    )
    assert row is not None
    return row["id"]


def lower_applied_at(application_id: int, floor: datetime.datetime) -> None:
    """Move an application's day back to `floor` if that is earlier. Never
    later: raising a floor could invalidate the matches already made against
    it."""
    db.execute(
        "UPDATE applications SET applied_at = %s WHERE id = %s AND applied_at > %s",
        (floor, application_id, floor),
    )


def dismiss(user_id: int, application_id: int, reason: str | None) -> None:
    """This application should never have existed: it stays, stops counting,
    and can be restored. Refused on any provenance but `email`."""
    application = owned(application_id, user_id)
    if application["source_provenance"] not in DISMISSIBLE:
        raise refuse(
            409,
            "TRACKER_APPLICATION",
            "only a mail-derived application can be dismissed; this one came from the tracker",
        )
    db.execute(
        "UPDATE applications SET dismissed_at = now(), dismissed_reason = %s, updated_at = now() "
        "WHERE id = %s",
        (reason, application_id),
    )


def restore(user_id: int, application_id: int) -> None:
    """Undo a dismissal."""
    owned(application_id, user_id)
    db.execute(
        "UPDATE applications SET dismissed_at = NULL, dismissed_reason = NULL, "
        "updated_at = now() WHERE id = %s",
        (application_id,),
    )
