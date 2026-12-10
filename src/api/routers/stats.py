"""A person's own numbers: the board's status counts and the application
funnel.

Every count reads the board as the person sees it (`_BOARD`, through
`api.board.visibility`), not `user_jobs`, whose rows outlive a posting's
membership.
"""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, grouped
from api.auth import require_user
from api.board import visibility
from api.board.person_state import PERSON_STATE
from api.identity import AuthedUser
from api.mail import applications
from api.mail.current import current_event, current_match

router = APIRouter()


# The rows the person sees, with their own board fields beside them. Every
# count below reads this rather than user_jobs, because a user_jobs row is
# not the board: the worker materialises one for every posting that ever
# passed, and the row outlives the posting's membership. Counted from
# user_jobs, "to apply" read 2,331 on 2026-09-07 while the board held 578,
# because 1,753 untouched rows carried postings the filters had since
# rejected or the person's expiry had aged out.
_BOARD = visibility.FAST.format(
    columns=f"j.id, j.source, uj.status, {applications.applied_on('uj')} AS date_applied, uj.hidden",
    extra="",
)


class StatusCount(BaseModel):
    """A status and how many board rows carry it. The empty string is the
    board's own name for "no status yet", not a missing value, which is why
    the query coalesces rather than letting null through."""

    status: str
    count: int


class SourceCounts(BaseModel):
    source: str
    total: int
    with_status: int
    applied: int


class SourceStatusCount(BaseModel):
    source: str
    status: str
    count: int


class AppliedWeek(BaseModel):
    week: datetime.date
    applied: int


class Totals(BaseModel):
    """`visible` is the postings the person can see (the board, less what
    they hid) and `acted_on` the postings they acted on (person state). Those
    are the two populations this page names (phase 2b).

    `applied` and `hidden` are the older user_jobs counts."""

    visible: int
    acted_on: int
    applied: int
    hidden: int


class Stats(BaseModel):
    totals: Totals
    by_status: list[StatusCount]
    by_source: list[SourceCounts]
    by_source_status: list[SourceStatusCount]
    applied_by_week: list[AppliedWeek]


# The board grouped by every key the page's three cuts need, read once and
# folded below. Status stays raw, so NULL and '' are separate groups as the
# per-source cut has always shown them; the status cut merges them. The
# ORDER BY keeps source in the database's collation, which Python's string
# order is not.
_BOARD_GROUPS = f"""
SELECT v.source, v.status, COUNT(*) AS count,
       COUNT(*) FILTER (WHERE v.date_applied IS NOT NULL) AS applied
FROM ({_BOARD}) v WHERE NOT COALESCE(v.hidden, FALSE)
GROUP BY v.source, v.status ORDER BY v.source, count DESC
"""


def _by_status(groups: list[dict[str, Any]]) -> list[StatusCount]:
    merged = grouped.by([{**g, "status": g["status"] or ""} for g in groups], "status")
    counts = [StatusCount(status=s, count=sum(g["count"] for g in gs)) for s, gs in merged.items()]
    return sorted(counts, key=lambda c: -c.count)


def _by_source(groups: list[dict[str, Any]]) -> list[SourceCounts]:
    sources = [
        SourceCounts(
            source=source,
            total=sum(g["count"] for g in gs),
            with_status=sum(g["count"] for g in gs if g["status"]),
            applied=sum(g["applied"] for g in gs),
        )
        for source, gs in grouped.by(groups, "source").items()
    ]
    return sorted(sources, key=lambda s: -s.total)


@router.get("/user/stats")
def stats(user: AuthedUser = Depends(require_user)) -> Stats:
    params = {"uid": user.id}
    groups = db.query(_BOARD_GROUPS, params)
    over_time = db.query_as(
        AppliedWeek,
        f"SELECT date_trunc('week', d.day)::date AS week, COUNT(*) AS applied "
        f"FROM (SELECT {applications.applied_on('uj')} AS day FROM user_jobs uj "
        "WHERE uj.user_id = %s) d WHERE d.day IS NOT NULL "
        "GROUP BY week ORDER BY week",
        (user.id,),
    )
    # `acted_on` is the rule populations.per_user_counts applies. That helper
    # also counts the board, which the groups above have already read.
    person = db.query_one(
        f"""
        SELECT COUNT(*) FILTER (WHERE {PERSON_STATE}) AS acted_on,
               COUNT(*) FILTER (WHERE {applications.applied_on("uj")} IS NOT NULL) AS applied,
               COUNT(*) FILTER (WHERE uj.hidden) AS hidden
        FROM user_jobs uj WHERE uj.user_id = %(uid)s
        """,
        params,
    )
    # An aggregate with no GROUP BY returns its row even for a person with
    # nothing tracked.
    assert person
    return Stats(
        totals=Totals(visible=sum(g["count"] for g in groups), **person),
        by_status=_by_status(groups),
        by_source=_by_source(groups),
        by_source_status=[
            SourceStatusCount(source=g["source"], status=g["status"] or "", count=g["count"])
            for g in groups
        ],
        applied_by_week=over_time,
    )


# Reaching a stage means an event of that kind ever arrived for the
# application, not that it is sitting there now - an application that was
# acknowledged and then rejected counts in both. That is what makes the
# numbers a funnel rather than a snapshot, and it is why they do not sum to
# the total.
_FUNNEL_STAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("acknowledged", ("acknowledgement",)),
    ("assessment", ("assessment_invite",)),
    ("interview", ("interview_invite", "interview_scheduled")),
    ("rejected", ("rejection",)),
    ("closed_by_employer", ("position_closed",)),
)

# `offer` is deliberately absent. 71 applications reach it against 53 reaching
# interview_invite, which is backwards on its face and is the club-acceptance
# misclassification showing through: student-organisation decisions and Model
# UN allocations currently classify as offers. A funnel reading "more offers
# than interviews" would discredit every other number beside it, so the stage
# is omitted and the omission is stated in the response rather than hidden.
_EXCLUDED_STAGES = {
    "offer": (
        "excluded pending a reclassification: some student-organisation and "
        "programme acceptances currently classify as job offers, which would "
        "make this stage read higher than interviews"
    )
}

# Below this a per-source rate is noise: the conventional floor for a binomial
# proportion, and the same one the board analytics use. Most sources sit far
# under it today because applications are only created when a tracked posting
# is marked applied, and that has mostly happened for one source.
_MIN_SOURCE_SAMPLE = 30

# The current event of each message whose current match is the application,
# the rule events_for applies. Every event joined to every match counted a
# kind a message was later corrected away from, and a stage for an
# application the message had been moved off.
_FUNNEL_SQL = f"""
WITH ev AS (
    SELECT DISTINCT am.application_id, e.kind
    FROM ({current_event("kind")}) e
    JOIN ({current_match("application_id")}) am ON am.message_id = e.message_id
    WHERE am.application_id IS NOT NULL
)
SELECT ap.id, j.source, array_agg(DISTINCT ev.kind) FILTER (WHERE ev.kind IS NOT NULL) AS kinds
FROM applications ap
LEFT JOIN jobs j ON j.id = ap.job_id
LEFT JOIN ev ON ev.application_id = ap.id
WHERE ap.user_id = %s AND ap.dismissed_at IS NULL
GROUP BY ap.id, j.source
"""


def _stage_counts(rows: list[dict]) -> dict[str, int]:
    counts = dict.fromkeys((name for name, _ in _FUNNEL_STAGES), 0)
    for row in rows:
        kinds = set(row["kinds"] or ())
        for name, triggers in _FUNNEL_STAGES:
            if kinds.intersection(triggers):
                counts[name] += 1
    return counts


class FunnelStage(BaseModel):
    """One stage with its own denominator. `reached` counts applications an
    event of that kind ever arrived for, so the stages overlap and do not sum
    to `of`."""

    stage: str
    reached: int
    of: int


class Funnel(BaseModel):
    applications: int
    stages: list[FunnelStage]
    below_sample_floor: bool


class SourceFunnel(Funnel):
    source: str


class ExcludedStage(BaseModel):
    """A stage left out, said out loud. A number quietly missing is worse
    than one that names why it is not here."""

    stage: str
    reason: str


class FunnelReport(BaseModel):
    overall: Funnel
    by_source: list[SourceFunnel]
    excluded_stages: list[ExcludedStage]
    min_sample: int


def _funnel(rows: list[dict]) -> Funnel:
    """The stages these applications reached, each over all of them."""
    total = len(rows)
    counts = _stage_counts(rows)
    return Funnel(
        applications=total,
        stages=[
            FunnelStage(stage=name, reached=counts[name], of=total) for name, _ in _FUNNEL_STAGES
        ],
        below_sample_floor=total < _MIN_SOURCE_SAMPLE,
    )


@router.get("/user/funnel")
def funnel(user: AuthedUser = Depends(require_user)) -> FunnelReport:
    """What happened to the applications, as counts with their denominator.

    Every stage ships `reached` and `of` rather than a percentage, because the
    prose that matters is "299 of 714", not "42%".

    The per-source breakdown is the one that decides whether a board is worth
    keeping - volume and survival say nothing about whether a source has ever
    produced an interview. It is thin today by construction: an application is
    created when a TRACKED posting is marked applied, and that has happened for
    essentially one source, so the rest report their real n and are flagged
    below the floor rather than rendered as zero rates.
    """
    rows = db.query(_FUNNEL_SQL, (user.id,))
    by_source: dict[str, list[dict]] = {}
    for row in rows:
        by_source.setdefault(row["source"] or "(not from a tracked posting)", []).append(row)
    return FunnelReport(
        overall=_funnel(rows),
        by_source=sorted(
            (
                SourceFunnel(source=source, **_funnel(source_rows).model_dump())
                for source, source_rows in by_source.items()
            ),
            key=lambda entry: -entry.applications,
        ),
        excluded_stages=[
            ExcludedStage(stage=stage, reason=reason) for stage, reason in _EXCLUDED_STAGES.items()
        ],
        min_sample=_MIN_SOURCE_SAMPLE,
    )
