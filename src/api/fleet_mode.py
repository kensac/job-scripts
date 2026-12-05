"""Whether this instance runs a fleet: more than one worker at once.

Most instances are one machine with one worker. The machinery for several
(per-worker task slots, address handoff, release comparison, per-worker and
per-address detectors) is noise there, so its settings are left out of the
admin config page and its detectors do not run until a fleet exists. Both stay
honoured: a fleet-only setting already stored still applies, and turning fleet
mode on shows it again.

The fact is derived from `worker_status`, which every worker writes from its
own heartbeat, so nobody has to declare a fleet for it to be noticed. The
`fleet_mode` setting overrides it in either direction.
"""

from __future__ import annotations

import logging
from typing import Literal

from api import db

logger = logging.getLogger(__name__)

Mode = Literal["auto", "on", "off"]
MODES: tuple[Mode, ...] = ("auto", "on", "off")

# How recently two workers must have run side by side for "auto" to call the
# instance a fleet. A week, so a host that is down for a few days (the case the
# fleet detectors exist to report) keeps them running, and an instance that
# shrank to one machine leaves fleet mode on its own within a week.
SEEN_WITHIN = "7 days"

# How long two workers' runs must overlap to count as two workers rather than
# one replaced by another. A worker whose name is its container's hostname
# gets a new name each time the container is recreated; the old row stops
# beating before the new one starts, so the two never overlap. Two heartbeats
# (api.health.WORKER_FRESH) is more than any handover between them takes.
OVERLAP_AT_LEAST = "2 minutes"


def derived() -> bool:
    """True when two distinct workers ran at the same time within
    SEEN_WITHIN. Only each worker's latest run is stored (started_at to
    last_seen), so this compares those."""
    row = db.query_one(
        """
        SELECT EXISTS (
            SELECT 1
            FROM worker_status a
            JOIN worker_status b ON a.name < b.name
            WHERE a.last_seen > now() - %(within)s::interval
              AND b.last_seen > now() - %(within)s::interval
              AND least(a.last_seen, b.last_seen) - greatest(a.started_at, b.started_at)
                  >= %(overlap)s::interval
        ) AS fleet
        """,
        {"within": SEEN_WITHIN, "overlap": OVERLAP_AT_LEAST},
    )
    return bool(row and row["fleet"])


def active() -> bool:
    """Whether fleet-only settings are shown and fleet-only detectors run."""
    mode = db.get_config("fleet_mode")
    if mode == "on":
        return True
    if mode == "off":
        return False
    return derived()
