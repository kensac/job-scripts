"""The Prometheus metrics every process exports, declared in one place.

Each process serves them on its own listener (serve). A metric is a process
value: it starts at zero on every restart, so a figure that must survive one
is seeded from the database at startup or read from the database instead.
"""

from __future__ import annotations

import os
import time

from prometheus_client import Counter, Gauge, Histogram, start_http_server
from prometheus_client.core import (
    REGISTRY,
    CounterMetricFamily,
    GaugeMetricFamily,
    HistogramMetricFamily,
)
from prometheus_client.registry import Collector
lazy from fastapi import FastAPI, Request

from api import db

HTTP_REQUESTS = Counter(
    "jobtracker_http_requests_total",
    "HTTP requests",
    ["method", "path", "status"],
)
HTTP_DURATION = Histogram(
    "jobtracker_http_request_duration_seconds",
    "HTTP request duration",
    ["method", "path"],
)
# A telemetry layer that never raises must count how often it silently
# failed, or "no events from a worker" cannot be told apart from "it is fine".
TELEMETRY_FAILURES = Counter(
    "jobtracker_telemetry_failures_total",
    "Telemetry records that could not be sent",
    ["kind"],
)
# A labelled counter exports nothing until its first increment, so "zero
# failures" and "the failure path was never reached" read the same on
# /metrics. The first roll found exactly that. Both children exist
# from process start, at zero, which is the number a health check can read.
for _kind in ("event", "exception"):
    TELEMETRY_FAILURES.labels(_kind)
# Zero failures cannot be told from zero attempts, and an operator read socket
# tables in three network namespaces to answer "is it shipping" for want of
# this. Every OTLP export attempt, by records in the batch.
TELEMETRY_EXPORTS = Counter(
    "jobtracker_telemetry_exports_total",
    "OTLP records the service tried to ship, by outcome",
    ["kind", "result"],
)
for _kind in ("traces", "logs"):
    for _result in ("ok", "failed"):
        TELEMETRY_EXPORTS.labels(_kind, _result)

TASKS_PROCESSED = Counter(
    "jobtracker_worker_tasks_total",
    "Worker tasks processed",
    ["kind", "status"],
)
AI_TOKENS = Counter(
    "jobtracker_ai_tokens_total",
    "AI tokens spent",
    ["key_source", "purpose"],
)
TASK_QUEUE_DEPTH = Gauge(
    "jobtracker_task_queue_depth",
    "Pending tasks",
)
OLDEST_PENDING_AGE = Gauge(
    "jobtracker_oldest_pending_task_age_seconds",
    "Age of the oldest pending task (SLO signal: growing = fleet behind)",
)
# The live feeds of this API process (api.live_events): streams open now, and
# streams ended because their reader stopped reading while events queued.
LIVE_STREAMS = Gauge(
    "jobtracker_live_streams",
    "Live event streams open in this process",
)
LIVE_STREAMS_CUT = Counter(
    "jobtracker_live_streams_cut_total",
    "Live event streams ended because the reader fell too far behind",
)
TASK_DURATION = Histogram(
    "jobtracker_task_duration_seconds",
    "Task wall time by kind",
    ["kind"],
    buckets=(1, 5, 15, 60, 300, 900, 3600, 7200),
)
AI_CALLS = Counter(
    "jobtracker_ai_calls_total",
    "AI API calls",
    ["provider", "model", "outcome"],  # ok | error | rate_limited | exhausted
)
AI_CALL_DURATION = Histogram(
    "jobtracker_ai_call_duration_seconds",
    "AI call latency",
    ["provider"],
    buckets=(0.5, 1, 2, 4, 8, 15, 30, 60, 120),
)
SCRAPES = Counter(
    "jobtracker_scrapes_total",
    "Page scrapes",
    ["outcome"],  # ok | empty
)
SCRAPE_DURATION = Histogram(
    "jobtracker_scrape_duration_seconds",
    "Scrape wall time",
    buckets=(1, 3, 5, 10, 20, 40, 60, 120),
)
CHECKS = Counter(
    "jobtracker_checks_total",
    "Fresh AI verdicts recorded",
    ["check_type", "outcome"],  # passed | rejected | failed
)
CACHED_VERDICTS = Counter(
    "jobtracker_cached_verdicts_total",
    "Checks skipped because a cached verdict existed",
)
WORKER_CONCURRENCY = Gauge(
    "jobtracker_worker_concurrency",
    "Current adaptive in-flight limit of this worker",
)
USERS_PROVISIONED = Counter(
    "jobtracker_users_provisioned_total",
    "User rows created by an authenticated request. A phantom identity from "
    "the proxy mints a real user silently, so this must be watchable.",
)

REAPER_REQUEUES = Counter(
    "jobtracker_reaper_requeues_total",
    "Tasks requeued after their worker died",
)
# By listing format (core.fetching.boards.formats, a fixed set), never by
# source: a label per source made one series per source and stage, 33k of them
# at 6.6k sources, and a /metrics page that took 17 s to render, which failed
# the worker's healthcheck through every big ingest. What each source pulled is
# on its ingest tasks (the admin ingest summary).
INGEST_JOBS = Counter(
    "jobtracker_ingest_jobs_total",
    "Postings through each ingest stage, by listing format",
    # stage: retired | fetched | title_pattern_missed | title_excluded | upserted | cached
    ["format", "stage"],
)
AI_COST_USD = Counter(
    "jobtracker_ai_cost_usd_total",
    "Estimated AI spend in USD (app-side pricing tables)",
    ["provider", "model", "key_source"],
)
PROVIDER_EXHAUSTED = Counter(
    "jobtracker_provider_exhausted_total",
    "Refusals a provider reported because the account cannot pay (api.model_fallback)",
    ["provider"],
)
MODEL_FALLBACK_REQUESTS = Counter(
    "jobtracker_model_fallback_requests_total",
    "Requests submitted on a fallback model because the routed model's provider was out of credit",
    ["purpose", "from_model", "to_model"],
)
BOARD_ROWS = Counter(
    "jobtracker_board_rows_total",
    "Automatic board row changes",
    ["action"],  # materialized | demoted
)
# What payload collection did (tasks.payload_collection); a dry run counts
# nothing. Bytes are the objects' sizes as the store listed them.
PAYLOAD_COLLECTION_OBJECTS = Counter(
    "jobtracker_payload_collection_objects_total",
    "Payload objects the collector marked, released, deleted or failed to delete",
    ["outcome"],  # marked | released | deleted | failed
)
PAYLOAD_COLLECTION_BYTES = Counter(
    "jobtracker_payload_collection_bytes_total",
    "Bytes of payload objects the collector marked, released or deleted",
    ["outcome"],  # marked | released | deleted
)
# What payload compression rewrote (tasks.payload_compression). Bytes are of
# the objects' JSON, except `stored`, what the rewritten objects take now.
PAYLOAD_COMPRESSION_OBJECTS = Counter(
    "jobtracker_payload_compression_objects_total",
    "Payload objects rewritten compressed, left as JSON, failed or mismatched",
    ["outcome"],  # rewritten | incompressible | failed | mismatched
)
PAYLOAD_COMPRESSION_BYTES = Counter(
    "jobtracker_payload_compression_bytes_total",
    "Bytes of payload objects rewritten compressed or left as JSON",
    ["outcome"],  # rewritten | incompressible | stored
)


def _queue_depth() -> float:
    row = db.query_one("SELECT COUNT(*) AS c FROM tasks WHERE status = 'pending'")
    return float(row["c"]) if row else 0.0


def _oldest_pending_age() -> float:
    row = db.query_one(
        "SELECT COALESCE(EXTRACT(EPOCH FROM now() - MIN(created_at)), 0) AS age "
        "FROM tasks WHERE status = 'pending'"
    )
    return float(row["age"]) if row else 0.0


def serve() -> bool:
    """Expose the default registry on JOBTRACKER_METRICS_PORT, an internal
    port never routed to the public. Unset, nothing listens: an instance
    without a Prometheus to read it opens no port it did not ask for. True
    when the server started."""
    port = os.environ.get("JOBTRACKER_METRICS_PORT", "").strip()
    if not port:
        return False
    TASK_QUEUE_DEPTH.set_function(_queue_depth)
    OLDEST_PENDING_AGE.set_function(_oldest_pending_age)
    start_http_server(int(port))
    return True


def instrument(app: FastAPI) -> None:
    @app.middleware("http")
    async def _metrics_middleware(request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)
        # Only a MATCHED route may become a label value. FastAPI sets
        # scope["route"] on a match and leaves it unset otherwise, so falling
        # back to the raw URL let every 404 mint a new time series - one
        # scanner walking /wp-login.php, /.env, /admin.php ... grows the
        # registry without bound until the metrics endpoint stops being
        # scrapeable. Unmatched requests all collapse into one bucket.
        route = request.scope.get("route")
        path = getattr(route, "path", None) or "<unmatched>"
        HTTP_REQUESTS.labels(request.method, path, str(response.status_code)).inc()
        HTTP_DURATION.labels(request.method, path).observe(time.monotonic() - start)
        return response


# The queue by kind. The two gauges above are fleet totals, which at 750
# boards are dominated by ingest and hide a stuck classify or a growing
# verify. Refreshed from the worker housekeeping tick rather than on scrape,
# so a gauge read never runs a query on the request path.
TASK_QUEUE_BY_KIND = Gauge(
    "jobtracker_task_queue_by_kind",
    "Tasks by kind and status (pending, running, waiting, awaiting_batch)",
    ["kind", "status"],
)
OLDEST_PENDING_AGE_BY_KIND = Gauge(
    "jobtracker_oldest_pending_task_age_by_kind_seconds",
    "Age of the oldest pending task, per kind",
    ["kind"],
)

_LIVE_STATUSES = ("pending", "running", "waiting", "awaiting_batch")


def refresh_queue_gauges() -> None:
    rows = db.query(
        "SELECT kind, status, COUNT(*) AS c, "
        "EXTRACT(EPOCH FROM now() - MIN(created_at) FILTER (WHERE status = 'pending')) AS oldest "
        "FROM tasks WHERE status = ANY(%s) GROUP BY kind, status",
        (list(_LIVE_STATUSES),),
    )
    # A kind that drained must read zero, not keep its last value.
    seen = {(r["kind"], r["status"]) for r in rows}
    for kind, status in list(TASK_QUEUE_BY_KIND._metrics):
        if (kind, status) not in seen:
            TASK_QUEUE_BY_KIND.labels(kind, status).set(0)
    for kind in list(OLDEST_PENDING_AGE_BY_KIND._metrics):
        if (kind[0], "pending") not in seen:
            OLDEST_PENDING_AGE_BY_KIND.labels(kind[0]).set(0)
    for r in rows:
        TASK_QUEUE_BY_KIND.labels(r["kind"], r["status"]).set(float(r["c"]))
        if r["status"] == "pending":
            OLDEST_PENDING_AGE_BY_KIND.labels(r["kind"]).set(float(r["oldest"] or 0))


# How long a resolved alert stayed open, in seconds. An alert that clears
# within a detector cycle or two (hourly) is a flap; one open for a month is a
# condition nobody acts on. Both are what alert quality is judged by.
ALERT_LIFETIME_BUCKETS = (3600, 7200, 6 * 3600, 86400, 3 * 86400, 7 * 86400, 30 * 86400)


class _HealthAlerts(Collector):
    """Data-health alerts by kind, read from health_alerts.

    The table is the truth and never loses a row, so every process that has
    refreshed exports the same numbers: opened and mailed as counters, open
    now as a gauge, and resolved alerts' lifetimes as a histogram. A
    dashboard takes `max by (kind, ...)` across instances. The rows are read
    on the worker housekeeping tick (refresh_alert_metrics), never on scrape;
    a process that has not refreshed yet exports nothing rather than zeros.
    """

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def collect(self):
        opened = CounterMetricFamily(
            "jobtracker_health_alerts_opened",
            "Data-health alerts ever opened",
            labels=["kind", "severity"],
        )
        mailed = CounterMetricFamily(
            "jobtracker_health_alerts_mailed",
            "Data-health alerts mailed to admins",
            labels=["kind", "severity"],
        )
        open_now = GaugeMetricFamily(
            "jobtracker_health_alerts_open",
            "Data-health alerts open now",
            labels=["kind", "severity"],
        )
        oldest = GaugeMetricFamily(
            "jobtracker_health_alert_oldest_open_seconds",
            "Age of the oldest open alert of a kind",
            labels=["kind"],
        )
        lifetime = HistogramMetricFamily(
            "jobtracker_health_alert_lifetime_seconds",
            "How long resolved data-health alerts stayed open",
            labels=["kind"],
        )
        oldest_by_kind: dict[str, float] = {}
        lifetimes: dict[str, dict] = {}
        for r in self.rows:
            labels = [r["kind"], r["severity"]]
            opened.add_metric(labels, r["opened"])
            mailed.add_metric(labels, r["mailed"])
            open_now.add_metric(labels, r["open"])
            if r["oldest_open"] is not None:
                oldest_by_kind[r["kind"]] = max(
                    oldest_by_kind.get(r["kind"], 0.0), float(r["oldest_open"])
                )
            kind = lifetimes.setdefault(
                r["kind"], {"within": [0] * len(ALERT_LIFETIME_BUCKETS), "n": 0, "sum": 0.0}
            )
            kind["within"] = [a + b for a, b in zip(kind["within"], r["within"], strict=True)]
            kind["n"] += r["resolved"]
            kind["sum"] += float(r["lifetime_sum"])
        for kind, age in oldest_by_kind.items():
            oldest.add_metric([kind], age)
        for kind, h in lifetimes.items():
            buckets = [
                (str(float(b)), n) for b, n in zip(ALERT_LIFETIME_BUCKETS, h["within"], strict=True)
            ]
            lifetime.add_metric([kind], [*buckets, ("+Inf", h["n"])], h["sum"])
        yield from (opened, mailed, open_now, oldest, lifetime)


HEALTH_ALERTS = _HealthAlerts()
REGISTRY.register(HEALTH_ALERTS)


def refresh_alert_metrics() -> None:
    within = ", ".join(
        f"COUNT(*) FILTER (WHERE resolved_at - first_seen <= make_interval(secs => {b}))"
        for b in ALERT_LIFETIME_BUCKETS
    )
    HEALTH_ALERTS.rows = db.query(
        f"""
        SELECT kind, severity, COUNT(*) AS opened, COUNT(notified_at) AS mailed,
               COUNT(*) FILTER (WHERE resolved_at IS NULL) AS open,
               COUNT(resolved_at) AS resolved,
               COALESCE(EXTRACT(EPOCH FROM SUM(resolved_at - first_seen)), 0) AS lifetime_sum,
               EXTRACT(EPOCH FROM now() - MIN(first_seen) FILTER (WHERE resolved_at IS NULL))
                   AS oldest_open,
               ARRAY[{within}] AS within
        FROM health_alerts GROUP BY kind, severity
        """
    )
