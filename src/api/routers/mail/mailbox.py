"""A person's own mail list and its per-kind counts."""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db
from api import params as params_
from api.auth import AuthedUser, require_user
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.mail import match as mail_match
from api.mail.current import current_event, current_match

router = APIRouter()

# Each sort's expression and the Postgres type its value has in a cursor.
_USER_MAIL_SORTS = {
    "sent_at": ("m.sent_at", "timestamptz"),
    "from_email": ("lower(m.from_email)", "text"),
    "subject": ("lower(m.subject)", "text"),
    "kind": ("ce.kind", "text"),
    "company": ("lower(coalesce(a.company_name, ce.detail->>'company'))", "text"),
}


class MailMessage(BaseModel):
    """One of a person's own messages: what arrived, what it was read as, and
    where it went.

    Not the debug row. An admin asks which messages the pipeline handled
    badly and needs the prefilter and the model; a person asks what arrived
    and which application it reached."""

    id: int
    subject: str | None
    from_email: str | None
    sent_at: datetime.datetime | None
    source: str
    kind: str | None
    confidence: str | None
    extracted_company: str | None
    application_id: int | None
    method: str | None
    company_name: str | None
    title: str | None


class UserMail(BaseModel):
    """The messages as a connection (api.connections), and the per-kind
    counts over the SAME predicate - so a tab's number and its contents
    cannot disagree.

    `messages`, `total` and `has_more` are the same page under the offset
    paging this route used to serve, kept while the deployed client still
    reads them and removed once it reads `nodes`."""

    nodes: list[MailMessage]
    page_info: PageInfo
    total_count: int
    messages: list[MailMessage]
    total: int
    has_more: bool
    by_kind: dict[str, int]


def _user_mail_predicate(
    user_id: int,
    *,
    kind: str | None,
    matched: bool | None,
    classified: bool | None,
    application_id: int | None,
    q: str | None,
) -> tuple[str, dict[str, Any]]:
    """The WHERE clause and its parameters for one person's mail list, over
    the `m` message, `ce` current event and `cm` current match aliases."""
    where = ["m.user_id = %(user)s"]
    params: dict[str, Any] = {"user": user_id}
    if kind is None and classified is None and application_id is None:
        # The default lens is job mail, not the mailbox. Nothing is filtered at
        # ingest, on purpose (core/mail_prefilter.py): a missed job email is
        # unrecoverable. That is a rule about what to STORE, not about what to
        # show - 58,201 of 67,226 messages (86.6%, measured 2026-09-03)
        # classify as not_job_related, so an unfiltered default hands a person
        # their whole mailbox.
        #
        # Nothing becomes unreachable: kind=not_job_related returns all 58,201
        # and classified=false returns the 158 nothing has looked at yet.
        # Naming any of those three narrowings replaces this lens rather than
        # stacking with it, which is why application_id is exempt - 638 matched
        # messages are classified not_job_related, and dropping them would make
        # "the messages behind this application" quietly untrue.
        where.append("ce.kind IS NOT NULL AND ce.kind <> 'not_job_related'")
    if kind:
        # Comma-separated for the same reason as stage: "replies" is rejection
        # AND offer AND interview_invite AND assessment_invite, and a lens the
        # client assembles from four requests is not the same set.
        where.append("ce.kind = ANY(%(kinds)s)")
        params["kinds"] = params_.csv(kind)
    if q:
        where.append("(m.subject ILIKE %(q)s OR m.from_email ILIKE %(q)s)")
        params["q"] = f"%{q}%"
    if classified is not None:
        # The backlog, reachable by its own name. Excluded from the unmatched
        # queue because nothing has looked at it yet, which is a different
        # state from the matcher having failed - and a queue that mixes them
        # asks a person to fix something no decision has been made about.
        where.append("ce.kind IS NOT NULL" if classified else "ce.kind IS NULL")
    if application_id is not None:
        # The reverse trip. Without it an application can only link to a
        # company text search, which returns a DIFFERENT set and would quietly
        # lie about being "the messages behind this application".
        where.append("cm.application_id = %(app)s")
        params["app"] = application_id
    if matched is True:
        where.append("cm.application_id IS NOT NULL")
    elif matched is False:
        # A queue of things to fix, not a list of everything without an
        # application. Personal mail correctly has no application and always
        # will, so including it made "unmatched" 63,598 - essentially the whole
        # mailbox - when the population a person can actually act on is 4,458.
        #
        # Three exclusions, each for its own reason:
        #   not_job_related      already right, and 83% of the corpus
        #   unclassified         nothing has looked yet; that is a backlog,
        #                        reachable as classified=false
        #   not_an_application   the matcher refused ON PURPOSE - a recruiter
        #                        approach belongs to no application by design
        #
        # /admin/mail excludes the third for the same reason.
        where.append(
            "cm.application_id IS NULL "
            "AND ce.kind IS NOT NULL AND ce.kind <> 'not_job_related' "
            "AND COALESCE(cm.method, '') <> %(refused)s"
        )
        params["refused"] = mail_match.NOT_AN_APPLICATION
    return " AND ".join(where), params


@router.get("/user/mail")
def user_mail(
    kind: str | None = Query(default=None),
    matched: bool | None = Query(default=None),
    classified: bool | None = Query(default=None),
    application_id: int | None = Query(default=None),
    sort: str = Query(default="sent_at"),
    dir: str = Query(default="desc"),
    q: str | None = Query(default=None),
    first: int | None = Query(default=None, ge=1, le=MAX_FIRST),
    after: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthedUser = Depends(require_user),
) -> UserMail:
    """The user's own mail, and what the pipeline did with each message.

    There was no way to see this without being an admin. `/admin/mail` is the
    debug view - it exists to answer "why did the classifier decide that", it
    spans every user, and it is gated behind infra-admin. Reading your own
    inbox should not require the permission to read everyone's.

    The two surfaces answer different questions and so are not the same query.
    An admin asks which messages the pipeline handled badly; a person asks what
    arrived and where it went. This returns the second: the current
    classification, whether it reached an application, and which one.
    """
    predicate, params = _user_mail_predicate(
        user.id,
        kind=kind,
        matched=matched,
        classified=classified,
        application_id=application_id,
        q=q,
    )
    # A whitelist, not interpolation of whatever arrives: this string is
    # concatenated into SQL, and an unknown value falls back rather than
    # reaching the database.
    if sort not in _USER_MAIL_SORTS:
        sort = "sent_at"
    expression, sort_type = _USER_MAIL_SORTS[sort]
    order = Keyset(
        sort=expression,
        sort_type=sort_type,
        tie="m.id",
        tie_type="bigint",
        descending=dir != "asc",
    )
    query = {
        "q": "user-mail",
        "kind": kind or "",
        "matched": matched,
        "classified": classified,
        "application_id": application_id,
        "search": q or "",
        "sort": sort,
        "dir": "desc" if order.descending else "asc",
    }
    position = decode_cursor(after, query) if after else None
    # The cursor when one is asked for; the offset only for the client that
    # predates it.
    paged = first is not None or after is not None
    size = first or limit

    base = f"""
        FROM email_messages m
        LEFT JOIN (
            {current_event("kind", "confidence", "detail")}
        ) ce ON ce.message_id = m.id
        LEFT JOIN (
            {current_match("application_id", "method")}
        ) cm ON cm.message_id = m.id
        LEFT JOIN applications a ON a.id = cm.application_id
        WHERE {predicate}
    """
    counted = db.query_one(f"SELECT count(*) AS n {base}", params)
    total = counted["n"] if counted else 0
    page_params = dict(params)
    past = order.after(position, page_params)
    rows = db.query(
        f"""
        SELECT m.id, m.subject, m.from_email, m.sent_at, m.source,
               ce.kind, ce.confidence,
               ce.detail->>'company' AS extracted_company,
               cm.application_id, cm.method,
               a.company_name, a.title,
               {expression} AS sort_value
        {base}
        AND {past}
        ORDER BY {order.order_by()}
        LIMIT %(size)s OFFSET %(offset)s
        """,
        {**page_params, "size": size + 1, "offset": 0 if paged else offset},
    )
    found, page_info = page_of(rows, size, query, lambda r: position_of(r["sort_value"], r["id"]))
    if not page_info.has_next_page:
        page_info = PageInfo(end_cursor=None, has_next_page=False)
    messages = [MailMessage(**{k: v for k, v in r.items() if k != "sort_value"}) for r in found]
    # Per-kind counts over the SAME predicate, so a tab's number and its
    # contents cannot disagree. One extra aggregate rather than one request per
    # tab - and without it mail tabs either show no counts or cost a round trip
    # each to display a number the server already had in hand.
    by_kind = {
        r["kind"]: r["n"]
        for r in db.query(f"SELECT ce.kind, count(*) AS n {base} GROUP BY ce.kind", params)
        if r["kind"]
    }
    return UserMail(
        nodes=messages,
        page_info=page_info,
        total_count=total,
        messages=messages,
        total=total,
        has_more=page_info.has_next_page,
        by_kind=by_kind,
    )
