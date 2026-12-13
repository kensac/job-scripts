"""The fleet itself: who is running what, judged worker by worker and
address by address.

Every check here judges one worker or one address apart from the rest: its
release against theirs, its idle time beside work it could claim, its fetch
failures against its own week, a host refusing it while others carry the
boards. They run only in fleet mode (api.fleet). On one worker a release cannot
be mixed and an address cannot be told apart from another; a worker that
stops claiming leaves pulls pending, which ingest_backlog reports, and a
refused address leaves its boards failing, which the board detectors report.
A single worker idle beside pending work of another kind goes unreported. Outside it the section reports nothing, and alerts it
opened resolve after the grace period like any other.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import Any

from api import db, fleet, hosts
from api.config_keys.health import FLEET_ROLL_MINUTES, QUEUE_STALL_MINUTES
from api.health.evidence import _int_from, _pct

logger = logging.getLogger(__name__)

# Below this many page fetches a worker's failure rate is noise.
MIN_FETCH_SAMPLES = 20


def _detect_fleet() -> list[dict[str, Any]]:
    if not fleet.active():
        return []
    return [
        *_mixed_releases(),
        *_stalled_workers(),
        *_failing_worker_fetches(),
        *_blocked_host_addresses(),
    ]


def _mixed_releases() -> list[dict[str, Any]]:
    """A live worker on a different release from most of the fleet.

    A roll recreates a host's containers from one image; a host whose pin
    stops following keeps heartbeating on its old one and looks healthy on
    every other count (one worker host, an hour behind, 2026-09-04). Only workers
    that have run longer than fleet_roll_minutes are compared, since hosts
    roll one at a time. The reference is the release most of those run.

    It was the release of whichever worker ran this check. data_health is a
    queued task, so a worker one Renovate bump behind flagged a host one
    bump ahead as "did not deploy": 33 alerts in ten days to 2026-11-21,
    every one cleared by the next roll. A commit cannot be ordered here, so
    the message names both releases and claims neither is older.
    """
    roll_minutes = FLEET_ROLL_MINUTES.read()
    settled = db.query(
        """
        SELECT name, release, EXTRACT(EPOCH FROM now() - started_at) / 60 AS minutes
        FROM worker_status
        WHERE last_seen > now() - %(fresh)s::interval
          AND started_at < now() - make_interval(mins => %(roll)s)
          AND release IS DISTINCT FROM 'unknown'
        ORDER BY name
        """,
        {"fresh": fleet.WORKER_FRESH, "roll": roll_minutes},
    )
    counts = Counter(r["release"] for r in settled if r["release"])
    if not counts:
        return []
    # ponytail: a tie picks the first counted; with an even split the alert
    # names one side, and either side is a pin worth reading.
    common, peers = counts.most_common(1)[0]
    return [
        {
            "kind": "fleet_mixed_release",
            "subject": r["name"],
            "severity": "critical",
            "message": (
                f"{r['name']} has run {r['release'] or 'an unknown release'} for "
                f"{r['minutes']:.0f} minutes while {peers} other worker(s) run {common}. "
                f"Hosts roll within {roll_minutes} minutes of each other, so this host's pin "
                "is not following the rest of the fleet."
            ),
            "detail": {
                "worker": r["name"],
                "worker_release": r["release"],
                "fleet_release": common,
                "minutes": round(float(r["minutes"]), 1),
            },
        }
        for r in settled
        if r["release"] != common
    ]


def _stalled_workers() -> list[dict[str, Any]]:
    """Idle, live workers with pending work they could claim older than
    `queue_stall_minutes`."""
    found: list[dict[str, Any]] = []
    stall_minutes = QUEUE_STALL_MINUTES.read()
    for r in db.query(
        f"""
        SELECT w.name, w.last_seen, o.n AS pending, o.kinds,
               EXTRACT(EPOCH FROM now() - o.at) / 60 AS oldest_minutes
        FROM worker_status w
        CROSS JOIN LATERAL (
            -- Per worker, not fleet-wide: a host that refuses ingest is not
            -- stalled by a queue full of ingest. The filters mirror
            -- _claim_task's, so this counts exactly what that worker would
            -- have taken had it been able to.
            SELECT MIN(t.created_at) AS at, COUNT(*) AS n,
                   array_agg(DISTINCT t.kind ORDER BY t.kind) AS kinds
            FROM tasks t
            WHERE t.status = 'pending'
              AND (cardinality(w.kinds) = 0 OR t.kind = ANY(w.kinds))
              AND NOT (t.kind = ANY(w.excluded_kinds))
              -- What the claim would refuse this worker is not work it could
              -- have taken: a pull waiting for its host's slot is not a stall.
              AND (t.not_before IS NULL OR t.not_before <= now())
              AND NOT EXISTS (
                  SELECT 1 FROM host_budget b
                  WHERE b.host = t.payload->>'host'
                    AND b.egress_group = COALESCE(w.egress_group, w.name)
                    AND (b.next_allowed_at > now() OR b.pulls_open_at > now()))
              AND NOT (COALESCE(t.payload->'refused_by', '[]'::jsonb)
                       ? COALESCE(w.egress_group, w.name))
              -- Nor a task its image has no handler for, or whose payload
              -- version it does not read (api.health.queue reports one no
              -- live worker reads).
              AND {fleet.reads_payload("w", "t")}
        ) o
        WHERE w.current_task_id IS NULL
          AND w.last_seen > now() - %(fresh)s::interval
          AND o.at < now() - make_interval(mins => %(stall)s)
        """,
        {"fresh": fleet.WORKER_FRESH, "stall": stall_minutes},
    ):
        found.append(
            {
                "kind": "queue_stalled",
                "subject": r["name"],
                "severity": "critical",
                "message": (
                    f"{r['name']} has reported idle while {r['pending']} tasks sit pending, the "
                    f"oldest for {r['oldest_minutes']:.0f} minutes ({', '.join(r['kinds'])}). A "
                    f"claim takes one poll, and this count already excludes kinds this "
                    "worker refuses, so it cannot be explained by its kind filters."
                ),
                "detail": {
                    "worker": r["name"],
                    "pending": r["pending"],
                    "kinds": r["kinds"],
                    "oldest_minutes": round(float(r["oldest_minutes"]), 1),
                    "stall_minutes": stall_minutes,
                },
            }
        )
    return found


def _failing_worker_fetches() -> list[dict[str, Any]]:
    # One worker's page fetches failing where they used to land: the
    # egress-blocked signature, per fleet host rather than per site.
    # Relative to the worker's own prior week, like extraction_failing.
    found: list[dict[str, Any]] = []
    for r in db.query(
        f"""
        SELECT worker,
               COALESCE(sum(COALESCE({_int_from("progress", "cached")}, 0) + COALESCE({_int_from("progress", "fetch_failed")}, 0))
                   FILTER (WHERE finished_at > now() - interval '24 hours'), 0) AS recent_total,
               COALESCE(sum({_int_from("progress", "fetch_failed")})
                   FILTER (WHERE finished_at > now() - interval '24 hours'), 0) AS recent_failed,
               COALESCE(sum(COALESCE({_int_from("progress", "cached")}, 0) + COALESCE({_int_from("progress", "fetch_failed")}, 0))
                   FILTER (WHERE finished_at BETWEEN now() - interval '8 days'
                           AND now() - interval '24 hours'), 0) AS base_total,
               COALESCE(sum({_int_from("progress", "fetch_failed")})
                   FILTER (WHERE finished_at BETWEEN now() - interval '8 days'
                           AND now() - interval '24 hours'), 0) AS base_failed
        FROM tasks
        WHERE kind = 'ingest_source' AND status = 'done' AND worker IS NOT NULL
          AND progress ? 'fetch_failed'
          AND created_at > now() - interval '8 days'
        GROUP BY worker
        """
    ):
        if r["recent_total"] < MIN_FETCH_SAMPLES or r["base_total"] < MIN_FETCH_SAMPLES:
            continue
        recent = _pct(r["recent_failed"], r["recent_total"])
        base = _pct(r["base_failed"], r["base_total"])
        if recent - base >= 0.25 and recent >= 0.5:
            found.append(
                {
                    "kind": "worker_fetches_failing",
                    "subject": r["worker"],
                    "severity": "warning",
                    "message": (
                        f"{r['recent_failed']} of {r['recent_total']} page fetches on "
                        f"{r['worker']} failed in 24h ({recent:.0%}, up from {base:.0%} over "
                        "the prior week) across every board it ingested. The other workers "
                        "are the control: if they are fine, this host's egress is being refused."
                    ),
                    "detail": dict(r),
                }
            )
    return found


def _blocked_host_addresses() -> list[dict[str, Any]]:
    # An address a host has shut out: refused repeatedly, never accepted. The
    # budget cannot open it and the work flows to the other addresses, but a
    # person should know one lane is dead against one host.
    return [
        {
            "kind": "address_blocked_by_host",
            "subject": r["host"],
            "severity": "warning",
            "message": (
                f"{r['host']} has refused every pull from {', '.join(r['addresses'])} "
                f"({r['refused']} refusals, nothing accepted). Other addresses carry "
                "its boards; this one needs a different exit or to be left alone."
            ),
            "detail": {"host": r["host"], "addresses": list(r["addresses"])},
        }
        for r in db.query(
            """
            SELECT host, array_agg(egress_group ORDER BY egress_group) AS addresses,
                   sum(refused) AS refused
            FROM host_budget WHERE ok = 0 AND refused >= %(n)s
            GROUP BY host
            """,
            {"n": hosts.BLOCKED_AFTER},
        )
    ]
