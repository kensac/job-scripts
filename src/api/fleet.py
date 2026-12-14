"""This instance's workers: when one counts as alive, and whether it runs a
fleet (more than one worker at once).

Most instances are one machine with one worker. The machinery for several
(per-worker task slot maps, address handoff, release comparison, the checks
that judge one worker or address apart from the rest) is noise there, so its
settings are left out of the admin config page and its detectors do not run
until a fleet exists. Both stay honoured: a fleet-only setting already stored
still applies, and turning fleet mode on shows it again.

The fact is derived from `worker_status.peer_seen_at`, which each worker
stamps from its own heartbeat while another has been running beside it, so
nobody has to declare a fleet for it to be noticed. The `fleet_mode` setting
overrides it in either direction.
"""

from __future__ import annotations

from typing import LiteralString

from api import db
from api.config_keys.fleet import FLEET_MODE
from core import payload_versions

# A worker whose last heartbeat is older than this is gone, not idle.
# Everything that asks which workers are live counts only those that beat
# within it: the admin fleet, queue and setup views, the health detectors,
# the host rate shares, and which kinds and fetch tiers some worker serves.
# Two heartbeats (api.worker.HEARTBEAT_SECONDS), so one late beat does not
# read as a dead worker.
WORKER_FRESH = "2 minutes"

# How recently two workers must have run side by side for "auto" to call the
# instance a fleet. A week, so a host that is down for a few days (the case the
# fleet detectors exist to report) keeps them running, and an instance that
# shrank to one machine leaves fleet mode on its own within a week.
SEEN_WITHIN = "7 days"

# How long two workers' runs must overlap to count as two workers rather than
# one replaced by another. A worker whose name is its container's hostname
# gets a new name each time the container is recreated; the old one stops
# beating before the new one starts, so the two never overlap. Two heartbeats
# (WORKER_FRESH) is more than any handover between them takes.
# Read by the heartbeat in api.worker, which stamps peer_seen_at.
OVERLAP_AT_LEAST = "2 minutes"


def claims_kind(worker: LiteralString, kind: LiteralString) -> LiteralString:
    """SQL that is true when the worker_status row aliased `worker` claims
    tasks of `kind` (a SQL expression): its allowlist is empty or names
    the kind, and its denylist, which it reports with what it lacks the
    means to run, does not (api.worker_lifecycle.claims)."""
    return (
        f"((cardinality({worker}.kinds) = 0 OR {kind} = ANY({worker}.kinds))"
        f" AND NOT ({kind} = ANY({worker}.excluded_kinds)))"
    )


def reads_payload(worker: LiteralString, task: LiteralString) -> LiteralString:
    """SQL that is true when the worker_status row aliased `worker` runs an
    image that reads the payload of the tasks row aliased `task`, as its
    claim would judge it (core.payload_versions). A worker whose report is
    missing or from another release is on an image older than the report,
    which claimed every version of each kind it ran."""
    return (
        f"({worker}.payload_reads IS NULL"
        f" OR {worker}.payload_reads_release IS DISTINCT FROM {worker}.release"
        f" OR {payload_versions.readable_sql(f'{worker}.payload_reads', task)})"
    )


def derived() -> bool:
    """True when some worker ran beside another within SEEN_WITHIN."""
    row = db.query_one(
        "SELECT EXISTS (SELECT 1 FROM worker_status "
        "WHERE peer_seen_at > now() - %s::interval) AS fleet",
        (SEEN_WITHIN,),
    )
    return bool(row and row["fleet"])


def active() -> bool:
    """Whether fleet-only settings are shown and fleet-only detectors run."""
    mode = FLEET_MODE.read()
    if mode == "on":
        return True
    if mode == "off":
        return False
    return derived()
