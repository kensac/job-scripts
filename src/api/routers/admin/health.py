"""What is broken: the open data-health alerts, and the failures behind them."""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db
from api.config_keys.health import ADMIN_STATS_CACHE_SECONDS
from api.health import alerts, detectors, subjects
from api.identity import AuthedUser
from api.routers.admin.shared import require_admin
from api.stale_cache import Stale
from core import page_fetches

router = APIRouter()


# Every column of health_alerts that HealthAlert declares, named once.
_ALERT_COLS = (
    "id, kind, subject, severity, message, detail, first_seen, last_seen, notified_at, resolved_at"
)


class HealthAlert(BaseModel):
    """An open or recently resolved alert.

    `subject_kind` is not a column. It says WHAT the subject is - a source, a
    host, a provider and user, a task kind - and is annotated on read from the
    one map in api.health, so an alert opened before the map existed still
    gets the right answer. It is null for a kind the map does not name.

    `detail` is whatever the detector that raised the alert had to show, so
    its shape is that detector's and is not declared further.
    """

    id: int
    kind: str
    subject: str
    severity: str
    message: str
    detail: dict[str, Any] | None
    first_seen: datetime.datetime
    last_seen: datetime.datetime
    notified_at: datetime.datetime | None
    resolved_at: datetime.datetime | None
    subject_kind: str | None


class ContentMix(BaseModel):
    """Where a source's check text came from over the last week. ATS text is
    free and scraped text is paid for, so a source sliding from one to the
    other is a cost change nothing else reports."""

    source: str
    ats_text: int
    scraped: int
    total: int


class DataHealth(BaseModel):
    """`suppressed` is always empty and is kept deliberately: a detector that
    is off and says nothing is indistinguishable from a detector that sees
    nothing, so a future suppression has somewhere to be reported."""

    suppressed: list[str]
    open: list[HealthAlert]
    recently_resolved: list[HealthAlert]
    content_mix: list[ContentMix]


def _alerts(selection: str) -> list[HealthAlert]:
    """The alerts `selection` (a WHERE clause and its ordering) keeps, each
    annotated with what its subject is."""
    return [
        HealthAlert(**a, subject_kind=subjects.subject_kind_for(a["kind"]))
        for a in db.query(f"SELECT {_ALERT_COLS} FROM health_alerts {selection}")
    ]


# A week of fetches joined to their jobs: 137k probes, 2.1 s of SQL on
# production (2026-11-01), and the dashboard refetches /health on every live
# tick. It is a week's mix, so a value a few minutes old reads the same.
_content_mix = Stale(
    lambda: db.query_as(
        ContentMix,
        """
        SELECT j.source,
               COUNT(*) FILTER (WHERE q.method = 'ats text') AS ats_text,
               COUNT(*) FILTER (WHERE q.method = 'scraped') AS scraped,
               COUNT(*) AS total
        FROM page_fetches q JOIN jobs j ON j.url = q.url
        WHERE q.created_at > now() - interval '7 days'
        GROUP BY j.source ORDER BY total DESC
        """,
    ),
    ADMIN_STATS_CACHE_SECONDS.read,
)


def warm() -> None:
    """Start computing the content mix in the background (api.app, at startup)."""
    _content_mix.warm()


@router.get("/health")
def data_health(user: AuthedUser = Depends(require_admin)) -> DataHealth:
    """Open data-health alerts plus recently resolved ones, so an upstream
    break is something you're told about rather than something you discover."""
    return DataHealth(
        suppressed=[],
        open=_alerts("WHERE resolved_at IS NULL ORDER BY severity, last_seen DESC"),
        recently_resolved=_alerts(
            "WHERE resolved_at > now() - interval '7 days' ORDER BY resolved_at DESC LIMIT 20"
        ),
        content_mix=_content_mix.get(),
    )


class Finding(BaseModel):
    """What a detector raised, before it was written to a row. The same four
    fields health_alerts stores, with no id: a finding that matches an alert
    already open updates it rather than opening a second."""

    kind: str
    subject: str
    severity: str
    message: str
    # Required, not optional: `alerts.record` already subscripts it, so a
    # detector that omitted it never reached a row in the first place.
    detail: dict[str, Any] | None


class HealthRun(BaseModel):
    """`open` is everything the detectors found; `new` is how much of it was
    not already open, which is what would have been notified."""

    open: int
    new: int
    alerts: list[Finding]
    failed_detectors: list[str]


@router.post("/health/check")
async def run_health_check(user: AuthedUser = Depends(require_admin)) -> HealthRun:
    """Run the detectors now instead of waiting for the hourly task."""
    run = detectors.detect()
    fresh = alerts.record(run)
    return HealthRun(
        open=len(run),
        new=len(fresh),
        alerts=[Finding(**f) for f in run],
        failed_detectors=run.failed_detectors,
    )


class FailurePivot(BaseModel):
    """Failures grouped by the worker that ran them and the host they were
    fetched from. `host` is read off the url, so a row with no url has none."""

    worker: str
    host: str | None
    check_type: str | None
    failures: int
    last_failure: datetime.datetime


class FailedCheck(BaseModel):
    """One failure behind a pivot row. `error` is the first 300 characters:
    a driver traceback is longer than the screen and the cause is at the front."""

    id: int
    created_at: datetime.datetime
    url: str | None
    check_type: str | None
    company: str | None
    job_title: str | None
    worker: str
    error: str | None
    reason: str | None


class FailureBreakdown(BaseModel):
    """`items` is empty unless the request named a worker or a host: the
    pivot is the whole fleet, and the individual failures are a drill-down."""

    rows: list[FailurePivot]
    items: list[FailedCheck]


# Failed model calls and failed page fetches, one row each, as `f`, kept to
# the window and to the worker and url host when the request names them. A
# row with no worker is filed under 'unknown', and a host is read off the url.
# A fetch that stopped short of the browser on a host without one
# (core.page_fetches.NEEDS_BROWSER) is left out: it is that host's setting,
# not the site refusing it, and would read as the IP-block signature below.
_FAILURES = f"""(
    SELECT id, created_at, url, check_type, company, job_title, worker, error, reason
    FROM ai_queries WHERE status = 'failed'
    UNION ALL
    SELECT id, created_at, url, 'content', NULL, NULL, worker, NULL, method
    FROM page_fetches WHERE status = 'failed' AND method IS DISTINCT FROM '{page_fetches.NEEDS_BROWSER}'
) f
WHERE created_at > now() - make_interval(hours => %(hours)s)
  AND (%(worker)s::text IS NULL OR COALESCE(worker, 'unknown') = %(worker)s)
  AND (%(host)s::text IS NULL OR substring(url from '//([^/]+)') = %(host)s)
"""


@router.get("/failures")
def failure_breakdown(
    hours: int = 24,
    worker: str | None = None,
    host: str | None = None,
    user: AuthedUser = Depends(require_admin),
) -> FailureBreakdown:
    """Failed checks pivoted by fleet host and URL host: one worker failing on
    hosts the others handle fine is the signature of an IP block. Pass worker
    and/or host to drill into the individual failures behind a pivot row."""
    hours = max(1, min(hours, 720))
    params: dict = {"hours": hours, "worker": worker, "host": host}
    rows = db.query_as(
        FailurePivot,
        f"""
        SELECT COALESCE(worker, 'unknown') AS worker,
               substring(url from '//([^/]+)') AS host,
               check_type, COUNT(*) AS failures,
               MAX(created_at) AS last_failure
        FROM {_FAILURES}
        GROUP BY 1, 2, 3 ORDER BY failures DESC LIMIT 100
        """,
        params,
    )
    items: list[FailedCheck] = []
    if worker or host:
        items = db.query_as(
            FailedCheck,
            f"""
            SELECT id, created_at, url, check_type, company, job_title,
                   COALESCE(worker, 'unknown') AS worker, left(error, 300) AS error, reason
            FROM {_FAILURES}
            -- By time: the two tables number their rows separately, so an id
            -- orders one table's failures and says nothing across them.
            ORDER BY created_at DESC, id DESC LIMIT 200
            """,
            params,
        )
    return FailureBreakdown(rows=rows, items=items)
