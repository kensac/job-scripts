"""Person pipeline summary, list, and application detail views."""

from __future__ import annotations

import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db
from api import params as params_
from api.auth import AuthedUser, require_user
from api.connections import MAX_FIRST, PageInfo, cursor_for, decode_cursor
from api.mail import match as mail_match
from api.mail import pipeline as mail_pipeline
from api.mail.current import current_match
from api.mail.pipeline import ApplicationEvent
from api.problem import refuse
from api.routers.mail.pipeline_rows import (
    ApplicationRow,
    PipelineApplication,
    application_rows_for_user,
    correction_actor_label,
)
from api.routers.mail.shared import Evidence, evidence_for

router = APIRouter()

_STAGE_SORT_RANK = {
    name: index
    for index, name in enumerate(
        (
            "applied",
            "acknowledged",
            "assessment",
            "interviewing",
            "offer",
            "rejected",
            "closed",
            "withdrawn",
        )
    )
}


def _instant(value: datetime.datetime | None) -> tuple[bool, float]:
    """A timestamp as a JSON-comparable pair: undated rows sort together,
    after every dated one, rather than at a stand-in date."""
    return (value is None, value.timestamp() if value is not None else 0.0)


# Every key ends in the row id, so the order is total and a cursor (the last
# node's key) names exactly one position in it. Each element is a JSON value
# (bool, number, string), because the cursor carries the key itself.
_PIPELINE_SORT_KEYS: dict[str, Any] = {
    "applied_at": lambda r: [*_instant(r.applied_at), r.id],
    "last_event_at": lambda r: [*_instant(r.last_event_at), r.id],
    "company": lambda r: [(r.company_name or "").lower(), r.id],
    "title": lambda r: [(r.title or "").lower(), r.id],
    "stage": lambda r: [_STAGE_SORT_RANK.get(r.stage, 99), r.id],
    "event_count": lambda r: [r.event_count, r.id],
}


class PipelineStage(BaseModel):
    """The stage vocabulary in process order, with which stages are over, so
    the lenses are read from here rather than copied into the client."""

    key: str
    label: str
    terminal: bool


class PipelineSummary(BaseModel):
    """Counts, not a funnel: terminal stages beat progress regardless of
    arrival order and a stage is recomputed rather than advanced, so nothing
    flows through anything.

    Dismissals are counted rather than hidden. They change every other number
    here, and a total that silently shrinks week to week with nothing
    explaining why is the failure this whole system keeps producing."""

    counts: dict[str, int]
    total: int
    with_evidence: int
    without_evidence: int
    dismissed: int
    stages: list[PipelineStage]


@router.get("/user/pipeline/summary")
def pipeline_summary(user: AuthedUser = Depends(require_user)) -> PipelineSummary:
    """Stage counts, derived by the same code that derives the list.

    An endpoint rather than a client-side sum: the moment the browser
    aggregates, the page owns a derivation the server owns, and the two drift
    the first time either changes. Counts, not a funnel - terminal stages beat
    progress regardless of arrival order and a stage is recomputed rather than
    advanced, so nothing flows through anything.
    """
    return _summary(application_rows_for_user(user.id))


def _summary(rows: list[PipelineApplication]) -> PipelineSummary:
    live = [r for r in rows if r.dismissed_at is None]
    counts: dict[str, int] = {}
    for row in live:
        counts[row.stage] = counts.get(row.stage, 0) + 1
    with_evidence = sum(1 for r in live if r.event_count)
    return PipelineSummary(
        counts=counts,
        total=len(live),
        with_evidence=with_evidence,
        without_evidence=len(live) - with_evidence,
        dismissed=len(rows) - len(live),
        stages=[
            PipelineStage(key=key, label=key.capitalize(), terminal=key in mail_pipeline.TERMINAL)
            for key in _STAGE_SORT_RANK
        ],
    )


class ApplicationAction(BaseModel):
    """An open ask, and what could ever close it without a person.

    `settles_on` is `mail_pipeline.settles_on`, not a second reading of it: an
    empty list means nothing that arrives can close this item, which is a
    different thing from an item still waiting, and such an item must not be
    rendered as a live obligation."""

    id: int
    user_id: int
    application_id: int | None
    event_id: int | None
    kind: str
    due_at: datetime.datetime | None
    resolved_at: datetime.datetime | None
    resolution: str | None
    resolved_by_event_id: int | None
    created_at: datetime.datetime
    settles_on: list[str]


class PipelineAction(ApplicationAction):
    """The same item on the list, which names the application it is about
    because the list has no application in hand."""

    company_name: str | None
    title: str | None


class Pipeline(BaseModel):
    """The applications as a connection (api.connections), with the open
    actions and the summary the page shows beside them.

    `applications`, `total` and `has_more` are the same page under the
    offset paging this route used to serve, kept while the deployed client
    still reads them and removed once it reads `nodes`."""

    nodes: list[PipelineApplication]
    page_info: PageInfo
    total_count: int
    applications: list[PipelineApplication]
    total: int
    has_more: bool
    filters: dict[str, list[str]]
    actions: list[PipelineAction]
    # The summary of every application, before any filter. The page loads
    # both at once, and each derivation is 400-580 ms of Python on
    # production, so the list carries the one it already did.
    summary: PipelineSummary


def _filter_pipeline_rows(
    rows: list[PipelineApplication],
    *,
    include_closed: bool,
    stage: str | None,
    provenance: str | None,
    tier: str | None,
    evidence: bool | None,
    silent_days: int | None,
    q: str | None,
) -> tuple[list[PipelineApplication], list[str], list[str]]:
    """The derived rows under the list's lenses, and the provenance and tier
    values as parsed, which the response echoes as applied filters."""
    # Comma-separated, because every lens worth having is multi-valued:
    # "waiting" is applied AND acknowledged, "over" is rejected AND closed AND
    # withdrawn. A single-valued filter makes a lens either impossible or a
    # client-side re-derivation of a set the server already knows.
    stages = set(params_.csv(stage))
    if stage == "dismissed":
        rows = [r for r in rows if r.dismissed_at is not None]
        stages = set()
    else:
        rows = [r for r in rows if r.dismissed_at is None]
    if not include_closed and not stages:
        rows = [r for r in rows if r.stage not in mail_pipeline.TERMINAL]
    if stages:
        rows = [r for r in rows if r.stage in stages]
    provenances, tiers = params_.csv(provenance), params_.csv(tier)
    if provenances:
        rows = [r for r in rows if r.source_provenance in provenances]
    if tiers:
        rows = [r for r in rows if r.strongest_tier in tiers]
    if silent_days is not None:
        # Applied, and nothing since. `evidence=false` is "no mail at all";
        # this is "no mail LATELY", which is the ghosting question and the one
        # a person actually asks. Measured against the last thing that
        # happened - a reply, or applying if nothing has - because silence
        # since an acknowledgement is still silence.
        cutoff = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=silent_days)
        rows = [
            r
            for r in rows
            if (last := r.last_event_at or r.applied_at) is not None
            and last < cutoff
            and r.stage not in mail_pipeline.TERMINAL
        ]
    if evidence is not None:
        # The summary reports with_evidence and without_evidence; without this
        # the numbers are not clickable and the population behind them is
        # unreachable.
        rows = [r for r in rows if bool(r.event_count) is evidence]
    if q:
        needle = q.lower()
        rows = [
            r
            for r in rows
            if needle in (r.company_name or "").lower() or needle in (r.title or "").lower()
        ]
    return rows, provenances, tiers


def _open_pipeline_actions(user_id: int) -> list[PipelineAction]:
    names = {
        r["id"]: r
        for r in db.query(
            "SELECT id, company_name, title FROM applications WHERE user_id = %s", (user_id,)
        )
    }
    return [
        PipelineAction(
            **item.model_dump(),
            company_name=names[item.application_id]["company_name"],
            title=names[item.application_id]["title"],
        )
        for item in mail_pipeline.action_items(user_id, open_only=True)
    ]


def _is_position(position: Any, sort: str) -> bool:
    """A cursor's position is the sort key of the node it was minted at."""
    if not isinstance(position, list) or not position:
        return False
    shapes = {
        "applied_at": (bool, float, int),
        "last_event_at": (bool, float, int),
        "company": (str, int),
        "title": (str, int),
        "stage": (int, int),
        "event_count": (int, int),
    }[sort]
    if len(position) != len(shapes):
        return False
    for value, shape in zip(position, shapes, strict=True):
        if shape is bool and not isinstance(value, bool):
            return False
        if shape is float and (isinstance(value, bool) or not isinstance(value, int | float)):
            return False
        if shape in (int, str) and (isinstance(value, bool) or not isinstance(value, shape)):
            return False
    return True


@router.get("/user/pipeline")
def pipeline(
    include_closed: bool = Query(default=False),
    stage: str | None = Query(default=None),
    provenance: str | None = Query(default=None),
    tier: str | None = Query(default=None),
    evidence: bool | None = Query(default=None),
    silent_days: int | None = Query(default=None, ge=0),
    sort: str = Query(default="applied_at"),
    dir: Literal["asc", "desc"] = "desc",
    q: str | None = Query(default=None),
    first: int | None = Query(default=None, ge=1, le=MAX_FIRST),
    after: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: AuthedUser = Depends(require_user),
) -> Pipeline:
    """The user's applications with their derived stage and open actions, as
    a connection: the `first` nodes after the cursor `after`.

    Stage is derived, so it cannot be filtered or paged in SQL. Both happen
    after derivation, which is why the bulk events query matters: the
    alternative is deriving a page's worth and having no idea what the totals
    are. The cursor is the last node's sort key, so an application whose
    stage moves between two reads neither repeats nor drops out of the rows
    that follow it. `limit` and `offset` page the same order for a client
    that predates the cursor.
    """
    if sort not in _PIPELINE_SORT_KEYS:
        sort = "applied_at"
    query = {
        "q": "pipeline",
        "include_closed": include_closed,
        "stage": stage or "",
        "provenance": provenance or "",
        "tier": tier or "",
        "evidence": evidence,
        "silent_days": silent_days,
        "search": q or "",
        "sort": sort,
        "dir": dir,
    }
    position = decode_cursor(after, query) if after else None
    if position is not None and not _is_position(position, sort):
        raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
    rows = application_rows_for_user(user.id)
    summary = _summary(rows)
    rows, provenances, tiers = _filter_pipeline_rows(
        rows,
        include_closed=include_closed,
        stage=stage,
        provenance=provenance,
        tier=tier,
        evidence=evidence,
        silent_days=silent_days,
        q=q,
    )
    # Sorted on the SET, not the page. A client sorting what it was handed
    # sorts one page of a filtered whole and reads as though it sorted
    # everything - which is a quiet lie rather than a missing feature.
    #
    # Stage sorts by how far through the process it is rather than
    # alphabetically, because "applied, acknowledged, interviewing" is the
    # order the word means and "acknowledged, applied, assessment" is not.
    key = _PIPELINE_SORT_KEYS[sort]
    descending = dir == "desc"
    rows.sort(key=key, reverse=descending)
    total = len(rows)
    if first is not None or after is not None:
        if position is not None:
            rows = [r for r in rows if (key(r) < position if descending else key(r) > position)]
        size = first or limit
        page = rows[:size]
        more = len(rows) > size
    else:
        page = rows[offset : offset + limit]
        more = offset + len(page) < total
    end = cursor_for(query, key(page[-1])) if page and more else None
    return Pipeline(
        nodes=page,
        page_info=PageInfo(end_cursor=end, has_next_page=more),
        total_count=total,
        applications=page,
        total=total,
        has_more=more,
        filters=params_.applied(provenance=provenances, tier=tiers),
        actions=_open_pipeline_actions(user.id),
        summary=summary,
    )


class MatchRow(BaseModel):
    """One match attempt on this application, with the message it was about.

    `in_force` is marked rather than left to position: latest-wins is per
    MESSAGE, so the row in force is not simply the last one in the list."""

    id: int
    message_id: int
    application_id: int | None
    method: str
    confidence: str | None
    rationale: str | None
    created_at: datetime.datetime
    actor_user_id: int | None
    subject: str | None
    from_email: str | None
    sent_at: datetime.datetime | None
    in_force: bool


class PipelineMatch(MatchRow):
    """The attempt, what it was decided FROM, and who decided it.

    Without `evidence` a person has to open their mail client to check a
    match, which is the same as not being able to check it. `corrected_by` is
    derived rather than stored: the same actor id reads as "you" to the owner
    and as an administrator to anyone else, so there is no second copy of that
    distinction to drift."""

    evidence: Evidence | None
    corrected_by: str


class PipelineDetail(ApplicationRow):
    """One application with everything that decided it.

    The stored row, the stage derived from the events, and the events and
    matches themselves. It carries the row's own fields rather than nesting
    them, which is what the list row does too, so a client holding either
    reads `company_name` the same way."""

    stage: str
    events: list[ApplicationEvent]
    matches: list[PipelineMatch]
    actions: list[ApplicationAction]


@router.get("/user/pipeline/{application_id}")
def pipeline_detail(
    application_id: int, user: AuthedUser = Depends(require_user)
) -> PipelineDetail:
    """One application, its events, the messages behind them, and its actions.

    Events come oldest-first with `in_force` marked explicitly rather than left
    to position: latest-wins is per MESSAGE, so the row in force is not simply
    the last one in the list.
    """
    app = db.query_one_as(
        ApplicationRow,
        """
        SELECT a.id, a.job_id, a.company_name, a.title, a.applied_at,
               a.source_provenance, a.dismissed_at, a.dismissed_reason,
               uj.status AS board_status
        FROM applications a
        LEFT JOIN user_jobs uj ON uj.job_id = a.job_id AND uj.user_id = a.user_id
        WHERE a.id = %s AND a.user_id = %s
        """,
        (application_id, user.id),
    )
    if app is None:
        raise refuse(404, "NOT_FOUND", "application not found")
    events = mail_pipeline.events_for(application_id)
    matches = db.query_as(
        MatchRow,
        f"""
            WITH touched AS (
                SELECT DISTINCT message_id FROM application_matches WHERE application_id = %(app)s
            ),
            current_match AS (
                {current_match("id")}
            )
            SELECT am.id, am.message_id, am.application_id, am.method, am.confidence,
                   am.rationale, am.created_at, am.actor_user_id,
                   m.subject, m.from_email, m.sent_at,
                   (cm.id = am.id) AS in_force
            FROM application_matches am
            JOIN touched tm ON tm.message_id = am.message_id
            JOIN email_messages m ON m.id = am.message_id
            JOIN current_match cm ON cm.message_id = am.message_id
            ORDER BY am.message_id, am.id
            """,
        {"app": application_id},
    )
    evidence = evidence_for(sorted({m.message_id for m in matches}))
    return PipelineDetail(
        **app.model_dump(),
        stage=mail_pipeline.stage_for(events, app.board_status),
        events=events,
        matches=[
            PipelineMatch(
                **m.model_dump(),
                evidence=evidence.get(m.message_id),
                corrected_by=correction_actor_label(
                    m.actor_user_id,
                    user.id,
                    # A match has no `model` column. The matcher's own rows
                    # carry its tier as the method; only a person writes
                    # 'manual' or 'detached'.
                    model=None if m.method in mail_match.HUMAN_METHODS else m.method,
                ),
            )
            for m in matches
        ],
        actions=[
            ApplicationAction(**item.model_dump())
            for item in mail_pipeline.action_items(user.id, application_id)
        ],
    )
