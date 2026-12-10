"""The apply queue: the postings on a person's board they have yet to apply to.

The extension walks it one posting at a time (open, fill, submit, next), so it
is the board narrowed to what is still worth an application: visible, not
hidden, no status or application day, no submitted fill, still listed and not
found closed. Newest first, because an early application is the one that gets
read.
"""

from __future__ import annotations

import datetime
from typing import get_args

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db
from api import params as params_
from api.auth import require_user
from api.board import visibility
from api.board.ats import ATS_SQL, AtsName
from api.connections import MAX_FIRST, PageInfo, cursor_for, decode_cursor
from api.identity import AuthedUser
from api.mail import applications
from api.problem import refuse
from core import catalog, verdict_reads
from core.derivations.compensation import CompBasis, CompPeriod
from core.verdict_reads import Openness

router = APIRouter()

_KNOWN_ATS = set(get_args(AtsName))

_COLUMNS = f"""
    j.id AS job_id, j.company, j.title, j.locations, j.url, ({ATS_SQL}) AS ats,
    j.date_posted, j.created_at AS added_at,
    pay.comp_min, pay.comp_max, pay.comp_text, pay.comp_currency,
    pay.comp_period, pay.comp_basis,
    {verdict_reads.closed_verdict("j.url")} AS closed_verdict
"""

# Applied by any of the three records that say so: the board's status, the
# tracker's application day, or a fill the person submitted. Closed is read
# from the projection (`posting_status`), since this filter runs over the whole
# visible board; the page's own rows show the live `closed_verdict`.
_UNAPPLIED = f"""
    AND COALESCE(uj.hidden, FALSE) = FALSE
    AND COALESCE(uj.status, '') = ''
    AND {applications.applied_on("uj")} IS NULL
    AND NOT EXISTS (
        SELECT 1 FROM application_fills f
        WHERE f.user_id = %(uid)s AND f.job_id = j.id AND f.submitted_at IS NOT NULL
    )
    AND {catalog.IS_AVAILABLE.format(job="j")}
    AND {verdict_reads.posting_status("j", "closed")} IS DISTINCT FROM 'rejected'
"""


class QueuedPosting(BaseModel):
    """One posting to apply to. `closed_verdict` is 'open' or null (never
    checked); a closed posting is not queued."""

    job_id: int
    company: str | None
    title: str | None
    locations: list[str]
    url: str
    ats: AtsName
    date_posted: datetime.datetime | None
    added_at: datetime.datetime
    # float, as on the board row: a Decimal would serialise as a string.
    comp_min: float | None
    comp_max: float | None
    comp_text: str | None
    comp_currency: str | None
    comp_period: CompPeriod | None
    comp_basis: CompBasis | None
    closed_verdict: Openness | None


class ApplyQueue(BaseModel):
    nodes: list[QueuedPosting]
    page_info: PageInfo
    total_count: int
    # The ATS names applied (`api.params.applied`), lowercased and limited to
    # the ones a board row can carry.
    filters: dict[str, list[str]]


def _position(position: object) -> tuple[datetime.datetime, int]:
    if (
        isinstance(position, list)
        and len(position) == 2
        and isinstance(position[0], str)
        and isinstance(position[1], int)
        and not isinstance(position[1], bool)
    ):
        try:
            return datetime.datetime.fromisoformat(position[0]), position[1]
        except ValueError:
            pass
    raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")


@router.get("/user/apply/queue")
def apply_queue(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    ats: str | None = None,
    user: AuthedUser = Depends(require_user),
) -> ApplyQueue:
    """The `first` unapplied postings after `after`, newest on the board first.

    `ats` narrows to the systems the caller can fill (the extension sends its
    own adapter names). A name no board row can carry is dropped, and a list
    that names none of them selects nothing rather than everything: the caller
    asked for a narrowing it cannot have.
    """
    named = list(dict.fromkeys(value.lower() for value in params_.csv(ats)))
    wanted = [name for name in named if name in _KNOWN_ATS]
    query = {"ats": wanted, "named": bool(named)}
    params: dict = {"uid": user.id, "limit": first + 1}
    extra = [_UNAPPLIED]
    if named:
        extra.append(f"AND ({ATS_SQL}) = ANY(%(ats)s)")
        params["ats"] = wanted
    selection = "\n".join(extra)
    keyset = ""
    if after:
        params["after_at"], params["after_id"] = _position(decode_cursor(after, query))
        keyset = "AND (j.created_at, j.id) < (%(after_at)s, %(after_id)s)"
    rows = db.query_as(
        QueuedPosting,
        visibility.FAST.format(
            columns=_COLUMNS,
            extra=f"{selection}\n{keyset}\nORDER BY j.created_at DESC, j.id DESC LIMIT %(limit)s",
        ),
        params,
    )
    total = db.query_one(visibility.FAST.format(columns="COUNT(*) AS n", extra=selection), params)
    more = len(rows) > first
    rows = rows[:first]
    end = rows[-1] if rows else None
    return ApplyQueue(
        nodes=rows,
        page_info=PageInfo(
            end_cursor=cursor_for(query, [end.added_at.isoformat(), end.job_id]) if end else None,
            has_next_page=more,
        ),
        total_count=total["n"] if total else 0,
        filters=params_.applied(ats=wanted),
    )
