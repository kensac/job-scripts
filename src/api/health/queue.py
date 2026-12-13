"""The queue: what is waiting, and what is wedged."""

from __future__ import annotations

import logging
from typing import Any

from api import db, fleet
from api.config_keys.fleet import INGEST_INTERVAL_MINUTES
from api.config_keys.health import (
    INGEST_BACKLOG_CYCLES,
    INGEST_OVERDUE_HOURS,
    QUEUE_STALL_MINUTES,
)

logger = logging.getLogger(__name__)


def _detect_queue() -> list[dict[str, Any]]:
    """The queue not moving when it should: pending ingests older than the
    cycle allows (the workers are behind the hour and boards are going
    stale). The threshold is persisted config, so an operator tunes it
    without a deploy. A worker idle beside work it could claim is judged per
    worker, in api.health.fleet. Pulls due for hours and still unclaimed
    are judged per host, with what holds them. Tasks no live worker's image
    can read are judged per kind."""
    return [*_ingest_backlog(), *_ingest_pulls_overdue(), *_unreadable_tasks()]


def _unreadable_tasks() -> list[dict[str, Any]]:
    """Per kind, pending tasks older than `queue_stall_minutes` that no live
    worker's image reads: a kind none has a handler for, or a payload
    version none reads (core.payload_versions).

    The claim leaves such a task for an image that reads it, so during a roll
    it waits for a rolled host. Once no image that reads it is left, it waits
    for ever and nothing else says so: queue_stalled counts only what a
    worker could claim. That happens when a release stops reading a version
    while tasks of it are still queued, or after a rollback past the release
    that started writing one. Nothing is reported while no worker is live,
    which is a different fault."""
    minutes = QUEUE_STALL_MINUTES.read()
    rows = db.query(
        f"""
        SELECT t.kind, array_agg(DISTINCT t.payload_version ORDER BY t.payload_version)
                   AS versions,
               COUNT(*) AS pending,
               EXTRACT(EPOCH FROM now() - MIN(t.created_at)) / 60 AS oldest_minutes
        FROM tasks t
        WHERE t.status = 'pending'
          AND t.created_at < now() - make_interval(mins => %(minutes)s)
          AND EXISTS (SELECT 1 FROM worker_status w
                      WHERE w.last_seen > now() - %(fresh)s::interval)
          AND NOT EXISTS (SELECT 1 FROM worker_status w
                          WHERE w.last_seen > now() - %(fresh)s::interval
                            AND {fleet.reads_payload("w", "t")})
        GROUP BY t.kind
        ORDER BY t.kind
        """,
        {"minutes": minutes, "fresh": fleet.WORKER_FRESH},
    )
    return [
        {
            "kind": "task_unreadable",
            "subject": r["kind"],
            "severity": "critical",
            "message": (
                f"{r['pending']} pending {r['kind']} tasks at payload version "
                f"{', '.join(str(v) for v in r['versions'])} have waited up to "
                f"{float(r['oldest_minutes']):.0f} minutes, and no live worker's image reads "
                "them. A roll under way ends this when a host that reads them comes up; "
                "otherwise a release stopped reading a version these still hold, or the "
                "fleet rolled back past the release that writes it. Roll a release that "
                "reads them, or cancel them."
            ),
            "detail": {
                "kind": r["kind"],
                "versions": r["versions"],
                "pending": r["pending"],
                "oldest_minutes": round(float(r["oldest_minutes"]), 1),
                "stall_minutes": minutes,
            },
        }
        for r in rows
    ]


def _ingest_pulls_overdue() -> list[dict[str, Any]]:
    """Per host, pending pulls due for longer than `ingest_overdue_hours`,
    with each address's hold on that host.

    Due is when the task could first be claimed: made, or due again after a
    deferral. The claim, and queue_stalled with it, skip a pull whose host
    holds every address off, so neither can see a hold that does not end;
    this counts the pull whatever holds it. A pull without a host (asked
    for by a person) is counted under its source's name."""
    hours = INGEST_OVERDUE_HOURS.read()
    rows = db.query(
        """
        WITH overdue AS (
            SELECT t.payload->>'host' AS paced_as,
                   COALESCE(t.payload->>'host', t.payload->>'source') AS host,
                   GREATEST(t.created_at, COALESCE(t.not_before, t.created_at)) AS due
            FROM tasks t
            WHERE t.kind = 'ingest_source' AND t.status = 'pending'
              AND GREATEST(t.created_at, COALESCE(t.not_before, t.created_at))
                  < now() - make_interval(hours => %(hours)s))
        SELECT o.host, COUNT(*) AS pending,
               EXTRACT(EPOCH FROM now() - MIN(o.due)) / 3600 AS oldest_hours,
               (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'address', b.egress_group,
                          'held_until', b.held_until,
                          'refused_streak', b.refused_streak)
                        ORDER BY b.egress_group), '[]'::jsonb)
                  FROM host_budget b
                 WHERE b.host = o.paced_as AND b.held_until > now()) AS held,
               EXISTS (SELECT 1 FROM host_budget b
                        WHERE b.host = o.paced_as AND b.pulls_open_at > now()
                          AND NOT COALESCE(b.held_until > now(), false)) AS pacing
        FROM overdue o
        GROUP BY o.host, o.paced_as
        ORDER BY 2 DESC
        """,
        {"hours": hours},
    )
    found: list[dict[str, Any]] = []
    for r in rows:
        held = r["held"] or []
        why = (
            "Addresses held off it (api.hosts): "
            + ", ".join(
                f"{h['address']} until {str(h['held_until'])[:16]} "
                f"after {h['refused_streak']} refusals in a row"
                for h in held
            )
            + "."
            if held
            else "No address is held off it, and its addresses are spacing their requests "
            "to the host's rate (host_requests_per_hour): the queue holds more than that "
            "rate makes in the overdue window."
            if r["pacing"]
            else "No address is held off it: no live worker that claims ingest is taking it."
        )
        found.append(
            {
                "kind": "ingest_pulls_overdue",
                "subject": r["host"],
                "severity": "critical",
                "message": (
                    f"{r['pending']} pulls from {r['host']} have been due for over "
                    f"{hours} hours, the oldest for {float(r['oldest_hours']):.0f}. {why}"
                ),
                "detail": {
                    "host": r["host"],
                    "pending": r["pending"],
                    "oldest_hours": round(float(r["oldest_hours"]), 1),
                    "overdue_hours": hours,
                    "held": held,
                },
            }
        )
    return found


def _ingest_backlog() -> list[dict[str, Any]]:
    """Pending ingests older than `ingest_backlog_cycles` ingest intervals."""
    found: list[dict[str, Any]] = []
    cycles = INGEST_BACKLOG_CYCLES.read()
    interval = INGEST_INTERVAL_MINUTES.read()
    limit_minutes = cycles * interval
    r = db.query_one(
        """
        SELECT COUNT(*) AS pending,
               EXTRACT(EPOCH FROM now() - MIN(created_at)) / 60 AS oldest_minutes,
               (SELECT COUNT(*) FROM tasks t2 WHERE t2.kind = 'ingest_source'
                  AND t2.finished_at > now() - interval '1 hour') AS done_last_hour
        FROM tasks WHERE kind = 'ingest_source' AND status = 'pending'
        """
    )
    if r and r["pending"] and float(r["oldest_minutes"] or 0) > limit_minutes:
        found.append(
            {
                "kind": "ingest_backlog",
                "subject": "ingest_source",
                "severity": "warning",
                "message": (
                    f"{r['pending']} ingests are pending and the oldest has waited "
                    f"{r['oldest_minutes']:.0f} minutes, past {cycles} cycles of "
                    f"{interval}. The fleet finished {r['done_last_hour']} in the "
                    "last hour; at that rate the pile is what the number says it is."
                ),
                "detail": {
                    "pending": r["pending"],
                    "oldest_minutes": round(float(r["oldest_minutes"]), 1),
                    "done_last_hour": r["done_last_hour"],
                    "limit_minutes": limit_minutes,
                },
            }
        )
    return found


# How many consecutive failed ingests mean a board is broken rather than
# unlucky. Measured over the week to 2026-09-04: no source failed more than
# once, and every failure was transient (a closed connection during a roll,
