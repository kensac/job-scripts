"""The administrator's home: is anything broken, and is the money on track.

One read for the dashboard rather than a dozen; the detail behind each figure
stays on the page that owns it (the queue, the batches tab, the health alerts,
the spend page, the inbox pages).

The page refetches this on the live tick, so what is read live is only what an
index answers: open alerts and inbox items, heartbeats, the open backlog,
batches not yet terminal, and this week's fleet spend. The two reads that walk
a window are served stale for admin_stats_cache_seconds and carry the time
they were counted: the day's finished tasks (tasks has no finished_at index,
and a pass over it took 1 to 3 s on a production copy of 875k tasks,
2026-11-29) and the spend trend (334k model calls in two weeks, 4.7 s on the
same copy).
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, fleet_mode, health
from api.auth import AuthedUser
from api.budget.fleet import FleetBudget, fleet_budget_status
from api.routers.admin.shared import require_admin
from api.spend.ledger import LedgerBucket, LedgerDay, read_ledger_breakdowns
from api.stale_cache import Stale
from core.batch import TERMINAL_STATES

router = APIRouter()

# The span "recently" means on the home page: finished work, batches and the
# failure counts beside the backlog. A day is the cadence every scheduled
# sweep runs within, so a kind with nothing in it is a kind that stopped.
RECENT_HOURS = 24
# The spend trend's span. Two weeks shows a weekly pattern twice, which is what
# tells a spike from the ordinary weekday rhythm.
SPEND_DAYS = 14


class KindActivity(BaseModel):
    """One task kind: what waits, what runs, and how the last day went.

    `in_flight` counts running, waiting and awaiting_batch together: all three
    are held by a worker or a provider rather than waiting for one.
    """

    kind: str
    pending: int
    oldest_pending_minutes: int | None
    in_flight: int
    done_recent: int
    failed_recent: int
    last_failed_at: datetime.datetime | None


class FleetOverview(BaseModel):
    """`alive` is a heartbeat younger than the health detectors' freshness
    window. `releases` is the distinct releases the live workers report, so
    more than one means a roll is half done. `fleet_mode` is
    api.fleet_mode.active(), which the navigation reads to show or leave out
    the pages about several workers (workers, queue by worker)."""

    workers: int
    alive: int
    busy: int
    releases: list[str]
    fleet_mode: bool


class BatchOverview(BaseModel):
    """Provider batches. `in_flight` are not yet terminal at the provider;
    the recent counts are batches that reached a terminal state in the window,
    by the time the poller last saw them change."""

    in_flight: int
    in_flight_requests: int
    oldest_in_flight_at: datetime.datetime | None
    completed_recent: int
    failed_recent: int
    expired_recent: int


class AttentionCounts(BaseModel):
    """What is waiting on a person. Alerts are the open data-health alerts by
    severity; the rest are open items in each inbox."""

    alerts_critical: int
    alerts_warning: int
    reports_open: int
    list_feedback_open: int
    source_requests_open: int


class SpendOverview(BaseModel):
    """Recorded spend over the trend window, and the fleet ceiling for the
    current UTC week. Both are this application's recorded estimates; the
    budget says what it does not cover in its own fields."""

    days: int
    # When the trend was counted; the budget beside it is read live.
    computed_at: datetime.datetime
    totals: LedgerBucket
    by_day: list[LedgerDay]
    fleet_budget: FleetBudget


class AdminOverview(BaseModel):
    generated_at: datetime.datetime
    recent_hours: int
    # When the per-kind finished counts were taken; the backlog is live.
    kinds_computed_at: datetime.datetime
    attention: AttentionCounts
    fleet: FleetOverview
    kinds: list[KindActivity]
    batches: BatchOverview
    spend: SpendOverview


class _Finished(BaseModel):
    kind: str
    done_recent: int
    failed_recent: int
    last_failed_at: datetime.datetime | None


class _FinishedWindow(BaseModel):
    computed_at: datetime.datetime
    rows: list[_Finished]


def _count_finished() -> _FinishedWindow:
    return _FinishedWindow(
        computed_at=datetime.datetime.now(datetime.UTC),
        rows=db.query_as(
            _Finished,
            """
            SELECT kind,
                   COUNT(*) FILTER (WHERE status = 'done') AS done_recent,
                   COUNT(*) FILTER (WHERE status = 'failed') AS failed_recent,
                   MAX(finished_at) FILTER (WHERE status = 'failed') AS last_failed_at
            FROM tasks
            WHERE finished_at > now() - make_interval(hours => %(hours)s)
            GROUP BY kind
            """,
            {"hours": RECENT_HOURS},
        ),
    )


_finished = Stale(_count_finished, lambda: int(db.get_config("admin_stats_cache_seconds")))


def _kinds(finished: _FinishedWindow) -> list[KindActivity]:
    """The open backlog, read live through idx_tasks_status, beside the
    window's finished counts. A kind appears if either side has it."""
    open_rows = {
        r["kind"]: r
        for r in db.query(
            """
            SELECT kind,
                   COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                   round(EXTRACT(EPOCH FROM now() - MIN(created_at)
                         FILTER (WHERE status = 'pending')) / 60) AS oldest_pending_minutes,
                   COUNT(*) FILTER (WHERE status <> 'pending') AS in_flight
            FROM tasks
            WHERE status IN ('pending', 'running', 'waiting', 'awaiting_batch')
            GROUP BY kind
            """
        )
    }
    done = {r.kind: r for r in finished.rows}
    kinds = [
        KindActivity(
            kind=kind,
            pending=open_rows[kind]["pending"] if kind in open_rows else 0,
            oldest_pending_minutes=(
                open_rows[kind]["oldest_pending_minutes"] if kind in open_rows else None
            ),
            in_flight=open_rows[kind]["in_flight"] if kind in open_rows else 0,
            done_recent=done[kind].done_recent if kind in done else 0,
            failed_recent=done[kind].failed_recent if kind in done else 0,
            last_failed_at=done[kind].last_failed_at if kind in done else None,
        )
        for kind in open_rows.keys() | done.keys()
    ]
    kinds.sort(key=lambda k: (-k.failed_recent, -k.pending, k.kind))
    return kinds


def _fleet() -> FleetOverview:
    row = db.query_one(
        """
        SELECT COUNT(*) AS workers,
               COUNT(*) FILTER (WHERE alive) AS alive,
               COUNT(*) FILTER (WHERE alive AND cardinality(current_task_ids) > 0) AS busy,
               COALESCE(array_agg(DISTINCT release ORDER BY release)
                        FILTER (WHERE alive AND release IS NOT NULL), '{}') AS releases
        FROM (
            SELECT current_task_ids, release,
                   last_seen > now() - %(fresh)s::interval AS alive
            FROM worker_status
        ) w
        """,
        {"fresh": health.WORKER_FRESH},
    )
    assert row
    return FleetOverview(**row, fleet_mode=fleet_mode.active())


def _batches() -> BatchOverview:
    row = db.query_one(
        """
        SELECT COUNT(*) FILTER (WHERE status <> ALL(%(terminal)s)) AS in_flight,
               COALESCE(SUM(requests) FILTER (WHERE status <> ALL(%(terminal)s)), 0)
                   AS in_flight_requests,
               MIN(submitted_at) FILTER (WHERE status <> ALL(%(terminal)s))
                   AS oldest_in_flight_at,
               COUNT(*) FILTER (WHERE status = 'completed' AND recent) AS completed_recent,
               COUNT(*) FILTER (WHERE status = 'failed' AND recent) AS failed_recent,
               COUNT(*) FILTER (WHERE status = 'expired' AND recent) AS expired_recent
        FROM (
            SELECT status, requests, submitted_at,
                   COALESCE(completed_at, updated_at) > now() - make_interval(hours => %(hours)s)
                       AS recent
            FROM ai_batches
            WHERE status <> ALL(%(terminal)s)
               OR COALESCE(completed_at, updated_at) > now() - make_interval(hours => %(hours)s)
        ) b
        """,
        {"terminal": sorted(TERMINAL_STATES), "hours": RECENT_HOURS},
    )
    assert row
    return BatchOverview(**row)


def _attention() -> AttentionCounts:
    row = db.query_one(
        """
        SELECT
          (SELECT COUNT(*) FROM health_alerts
           WHERE resolved_at IS NULL AND severity = 'critical') AS alerts_critical,
          (SELECT COUNT(*) FROM health_alerts
           WHERE resolved_at IS NULL AND severity <> 'critical') AS alerts_warning,
          (SELECT COUNT(*) FROM reports WHERE status = 'open') AS reports_open,
          (SELECT COUNT(*) FROM job_list_feedback WHERE status = 'open') AS list_feedback_open,
          (SELECT COUNT(*) FROM source_requests WHERE status = 'open') AS source_requests_open
        """
    )
    assert row
    return AttentionCounts(**row)


class _SpendTrend(BaseModel):
    computed_at: datetime.datetime
    totals: LedgerBucket
    by_day: list[LedgerDay]


def _read_trend() -> _SpendTrend:
    ledger = read_ledger_breakdowns({"days": SPEND_DAYS})
    return _SpendTrend(
        computed_at=datetime.datetime.now(datetime.UTC),
        totals=ledger.totals,
        by_day=ledger.by_day,
    )


_trend = Stale(_read_trend, lambda: int(db.get_config("admin_stats_cache_seconds")))


def _spend() -> SpendOverview:
    trend = _trend.get()
    return SpendOverview(
        days=SPEND_DAYS,
        computed_at=trend.computed_at,
        totals=trend.totals,
        by_day=trend.by_day,
        fleet_budget=FleetBudget(**fleet_budget_status()),
    )


@router.get("/overview")
def overview(user: AuthedUser = Depends(require_admin)) -> AdminOverview:
    """Everything the admin home shows, as counts: what needs a person, the
    fleet, each task kind's backlog and last day, provider batches, and
    recorded spend against the weekly fleet ceiling."""
    finished = _finished.get()
    return AdminOverview(
        generated_at=datetime.datetime.now(datetime.UTC),
        recent_hours=RECENT_HOURS,
        kinds_computed_at=finished.computed_at,
        attention=_attention(),
        fleet=_fleet(),
        kinds=_kinds(finished),
        batches=_batches(),
        spend=_spend(),
    )
