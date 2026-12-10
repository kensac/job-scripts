"""Admin worker heartbeats, activity, and queue throughput routes."""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, fleet_mode, health
from api.fetching import REPORTED_BROWSER
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import SUMMARY_MAX_HOURS, require_admin
from api.task_admission import TaskProgress

router = APIRouter()


class FleetWorker(BaseModel):
    """One worker, as its heartbeat and its current task leave it.

    `alive` is the heartbeat being younger than `health.WORKER_FRESH`, the
    window /queue's `fresh` uses, resolved in SQL so every reader agrees on
    the same clock. The task fields are null when the
    worker is idle: they come from a join on a task that is still running.
    A worker running several tasks at once (worker_task_slots) names them all
    in `current_task_ids` and its adaptive limit in `task_limit`; the task
    fields describe the oldest. `browser` is whether it runs the browser
    fetch tier (JOBTRACKER_BROWSER_FETCH), null for an image older than that
    report, which always did.
    """

    name: str
    started_at: datetime.datetime
    last_seen: datetime.datetime
    current_task_id: int | None
    current_task_ids: list[int]
    task_limit: int | None
    release: str | None
    browser: bool | None
    alive: bool
    task_kind: str | None
    task_status: str | None
    task_progress: TaskProgress | None
    task_started_at: datetime.datetime | None
    done_24h: int | None
    failed_24h: int | None


class FleetWorkers(BaseModel):
    """`fleet_mode` is api.fleet_mode.active(): the page is about several
    workers, and an instance running one may leave it out of its navigation."""

    rows: list[FleetWorker]
    fleet_mode: bool


@router.get("/workers")
def list_workers(user: AuthedUser = Depends(require_admin)) -> FleetWorkers:
    """Live fleet view: every worker's heartbeat, what it's running right now,
    and its last-24h throughput."""
    rows = db.query_as(
        FleetWorker,
        f"""
        SELECT w.name, w.started_at, w.last_seen, w.current_task_id, w.current_task_ids,
               w.task_limit, w.release, {REPORTED_BROWSER} AS browser,
               w.last_seen > now() - %(fresh)s::interval AS alive,
               t.kind AS task_kind, t.status AS task_status, t.progress AS task_progress,
               t.started_at AS task_started_at,
               COALESCE(stats.done_24h, 0) AS done_24h,
               COALESCE(stats.failed_24h, 0) AS failed_24h
        FROM worker_status w
        LEFT JOIN tasks t ON t.id = w.current_task_id AND t.status = 'running'
        -- One pass over the day's finished tasks, grouped by worker. tasks
        -- has no finished_at index, so the per-worker lateral this replaces
        -- scanned all 554k tasks once per worker: 4.7 s for 7 workers on
        -- production, against 0.25 s for this (2026-11-01).
        LEFT JOIN (
            SELECT worker,
                   COUNT(*) FILTER (WHERE status = 'done') AS done_24h,
                   COUNT(*) FILTER (WHERE status = 'failed') AS failed_24h
            FROM tasks WHERE finished_at > now() - interval '24 hours'
            GROUP BY worker
        ) stats ON stats.worker = w.name
        ORDER BY w.name
        """,
        {"fresh": health.WORKER_FRESH},
    )
    return FleetWorkers(rows=rows, fleet_mode=fleet_mode.active())


class WorkerForgotten(BaseModel):
    ok: bool
    forgotten: str


@router.delete("/workers/{name}")
def forget_worker(name: str, user: AuthedUser = Depends(require_admin)) -> WorkerForgotten:
    """Drop a worker that stopped heartbeating from the fleet list. A host
    retired or renamed (laptop, desktop, worker-2) otherwise stays listed
    as offline forever. A live worker is refused: it would re-register on
    its next beat, so forgetting it only hides it for a minute. Its tasks
    keep the name they ran under."""
    row = db.query_one(
        "DELETE FROM worker_status WHERE name = %(name)s "
        "AND last_seen <= now() - %(fresh)s::interval RETURNING name",
        {"name": name, "fresh": health.WORKER_FRESH},
    )
    if row:
        return WorkerForgotten(ok=True, forgotten=name)
    if db.query_one("SELECT 1 FROM worker_status WHERE name = %s", (name,)):
        raise refuse(409, "WORKER_ALIVE", f"{name} is still heartbeating")
    raise refuse(404, "NOT_FOUND", "unknown worker")


class PendingKind(BaseModel):
    """What is waiting, and how long the oldest of it has waited. The age is
    what turns a pending count into "something is stuck"."""

    kind: str
    pending: int
    oldest_minutes: int | None


class RunningTask(BaseModel):
    """A task a worker holds right now. `source` is lifted out of the payload
    because an ingest is most of the queue and the board is what identifies
    it; every other kind has none."""

    id: int
    kind: str
    worker: str | None
    status: str
    started_at: datetime.datetime | None
    progress: dict[str, Any] | None
    source: str | None


class ThroughputBucket(BaseModel):
    """One hour of one worker on one kind. This is what makes a pending count
    an ETA, so it is per worker and per kind rather than a fleet average."""

    hour: datetime.datetime
    worker: str | None
    kind: str
    done: int
    failed: int
    avg_seconds: int | None


class WorkerHeartbeat(BaseModel):
    """The fleet, thinner than /workers: no throughput and no running task,
    because this answers "is anybody there" beside the queue numbers."""

    name: str
    started_at: datetime.datetime
    last_seen: datetime.datetime
    current_task_id: int | None
    current_task_ids: list[int]
    fresh: bool


class QueueSummary(BaseModel):
    """`fleet_mode` as on FleetWorkers."""

    hours: int
    pending: list[PendingKind]
    in_flight: list[RunningTask]
    throughput: list[ThroughputBucket]
    workers: list[WorkerHeartbeat]
    fleet_mode: bool


@router.get("/queue")
def queue_summary(hours: int = 6, user: AuthedUser = Depends(require_admin)) -> QueueSummary:
    """The queue as numbers a person can act on: what is waiting, for how
    long, per kind; who is doing what; and the fleet's throughput per hour,
    which is what turns a pending count into an ETA."""
    hours = max(1, min(hours, SUMMARY_MAX_HOURS))
    return QueueSummary(
        hours=hours,
        fleet_mode=fleet_mode.active(),
        pending=db.query_as(
            PendingKind,
            """
            SELECT kind, COUNT(*) AS pending,
                   round(EXTRACT(EPOCH FROM now() - MIN(created_at)) / 60) AS oldest_minutes
            FROM tasks WHERE status = 'pending' GROUP BY kind ORDER BY pending DESC
            """,
        ),
        in_flight=db.query_as(
            RunningTask,
            """
            SELECT id, kind, worker, status, started_at, progress,
                   payload->>'source' AS source
            FROM tasks WHERE status IN ('running', 'waiting', 'awaiting_batch')
            ORDER BY started_at
            """,
        ),
        throughput=db.query_as(
            ThroughputBucket,
            """
            SELECT date_trunc('hour', finished_at) AS hour, worker, kind,
                   COUNT(*) FILTER (WHERE status = 'done') AS done,
                   COUNT(*) FILTER (WHERE status = 'failed') AS failed,
                   round(avg(EXTRACT(EPOCH FROM finished_at - started_at))) AS avg_seconds
            FROM tasks
            WHERE finished_at > now() - make_interval(hours => %(hours)s)
              AND started_at IS NOT NULL
            GROUP BY 1, 2, 3 ORDER BY 1 DESC, 2, 3
            """,
            {"hours": hours},
        ),
        workers=db.query_as(
            WorkerHeartbeat,
            """
            SELECT name, started_at, last_seen, current_task_id, current_task_ids,
                   last_seen > now() - %(fresh)s::interval AS fresh
            FROM worker_status ORDER BY name
            """,
            {"fresh": health.WORKER_FRESH},
        ),
    )
