"""The queue: what is waiting, and what is wedged."""

from __future__ import annotations

import logging
from typing import Any

from api import db

logger = logging.getLogger(__name__)


def _detect_queue() -> list[dict[str, Any]]:
    """The queue not moving when it should: pending ingests older than the
    cycle allows (the workers are behind the hour and boards are going
    stale). The threshold is persisted config, so an operator tunes it
    without a deploy. A worker idle beside work it could claim is judged per
    worker, in api.health.fleet."""
    return _ingest_backlog()


def _ingest_backlog() -> list[dict[str, Any]]:
    """Pending ingests older than `ingest_backlog_cycles` ingest intervals."""
    found: list[dict[str, Any]] = []
    cycles = int(db.get_config("ingest_backlog_cycles"))
    interval = int(db.get_config("ingest_interval_minutes"))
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
