"""How often each source is pulled, and how many pulls one cycle schedules.

A source's interval is computed from what its own pulls see. After a pull
that saw a posting appear, come back, or leave (any source_observations row,
catalog.observe), it is ingest_target_hours. After a complete pull that saw
none it doubles, up to ingest_ceiling_hours. A partial pull that saw none
leaves it as it was, because a pull that could not see everything cannot say
nothing changed. The stored value is sources.pull_interval_hours.

The interval a reader uses (`INTERVAL_SQL`) is the stored one read inside the
current settings: no shorter than the target, no longer than the ceiling or
the source's own cap (sources.pull_cap_hours, "pull at least every N hours").
So a change to either setting applies at once, without rewriting a row.
Failure back-off (queue.pull_wait_hours) starts from it, and still wins.

Each scheduling cycle enqueues pulls whose estimated requests fit within
ingest_requests_per_minute times the cycle's minutes, counting the pulls the
cycle has already enqueued. The estimate is the requests the source's last
pull made (sources.pull_requests), or its format's default until one is
measured. Due pulls are taken overdue first (no pull within the source's cap,
or the ceiling), each group in an order shuffled afresh each cycle, so the
same sources do not always wait. The shuffle is seeded by the cycle, so every
worker running the pass in one cycle takes the same pulls in the same order
and the dedupe keys keep them to one each. A host with a request rate
(host_requests_per_hour) takes no more than its addresses can make at that
rate over the cycle, less what its waiting pulls will make (api.hosts.room):
boards on it are pulled as often as the host allows, never queued past it.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from api import db
from core.fetching import boards
from core.fetching.hosts import pace_key

# What a new image writes into sources.ingest_interval_hours for a source
# with no cap, so an image from before the computed interval, which reads
# only that column, pulls it daily as it did.
LEGACY_INTERVAL_HOURS = 24

# The API's descriptions of a source's cadence. pull_cap_hours is the
# source's own cap; ingest_interval_hours, the field the admin surfaces have
# always read, stays a number: the longest the source goes unpulled.
CAP_DESCRIPTION = (
    "Pull at least every N hours (optional): the source's own cap, 1 to 168, on the "
    "interval the scheduler computes from how often the board changes. Null for none; "
    "in a request, null clears it."
)
INTERVAL_DESCRIPTION = (
    "The longest, in hours, this source goes between pulls: its cap (pull_cap_hours) "
    "when it has one below ingest_ceiling_hours, else the ceiling. It is pulled more "
    "often while its postings change. In a request, a number sets the cap."
)

# The interval a reader uses, for a row `s` of sources. GREATEST and LEAST
# skip NULLs, so an interval never computed reads as the target and a
# source with no cap is bounded by the ceiling alone. Needs `params()`.
INTERVAL_SQL = (
    "LEAST(GREATEST(s.pull_interval_hours, %(cadence_target)s), "
    "%(cadence_ceiling)s, s.pull_cap_hours)"
)

# The longest a source may go without a pull: its cap, or the ceiling.
OVERDUE_SQL = "LEAST(%(cadence_ceiling)s, s.pull_cap_hours)"

# Requests a pull of each format makes, until a source's own pull is
# measured. From #2161's capacity table: average listings per pull over each
# format's page size on production, 2026-12-04 (Workday 2026-11-29). A
# Workable board is one request: its widget feed is unpaged (boards.workable).
DEFAULT_REQUESTS = {
    "greenhouse": 1,
    "ashby": 1,
    "lever": 1,
    "workable": 1,
    "smartrecruiters": 10,
    "workday": 28,
    "eightfold": 185,
}
OTHER_FORMAT_REQUESTS = 2


@dataclass(frozen=True)
class Cadence:
    """The settings a computed interval is read within."""

    target: int
    ceiling: int

    def interval(self, computed: int | None, cap: int | None) -> int:
        """The interval a source pulls at: INTERVAL_SQL, in Python."""
        hours = max(computed or self.target, self.target)
        return min(hours, self.ceiling, cap if cap is not None else self.ceiling)

    def after_pull(self, computed: int | None, changed: bool, complete: bool) -> int:
        """The interval to store after a pull: the target after a change,
        doubled after a complete pull with none, unchanged otherwise."""
        current = max(computed or self.target, self.target)
        if changed:
            return self.target
        if complete:
            return min(current * 2, self.ceiling)
        return min(current, self.ceiling)


def pulled_at_least(cap: int | None, current: Cadence | None = None) -> int:
    """ingest_interval_hours as the API serves it: the cap, or the ceiling."""
    ceiling = (current or cadence()).ceiling
    return min(cap, ceiling) if cap is not None else ceiling


def served(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows carrying pull_cap_hours, with ingest_interval_hours as served."""
    current = cadence()
    return [
        {**row, "ingest_interval_hours": pulled_at_least(row["pull_cap_hours"], current)}
        for row in rows
    ]


def cadence() -> Cadence:
    return Cadence(
        target=int(db.get_config("ingest_target_hours")),
        ceiling=int(db.get_config("ingest_ceiling_hours")),
    )


def params(current: Cadence | None = None) -> dict[str, int]:
    """The parameters INTERVAL_SQL and OVERDUE_SQL name."""
    current = current or cadence()
    return {"cadence_target": current.target, "cadence_ceiling": current.ceiling}


def record_pull(source: str, *, changed: bool, complete: bool, requests: int) -> int:
    """Store what a successful pull says of its source's interval and
    requests, and return the interval stored."""
    current = cadence()
    row = db.query_one("SELECT pull_interval_hours FROM sources WHERE name = %s", (source,))
    if row is None:
        return current.target
    hours = current.after_pull(row["pull_interval_hours"], changed, complete)
    db.execute(
        "UPDATE sources SET pull_interval_hours = %s, pull_requests = %s WHERE name = %s",
        (hours, requests, source),
    )
    return hours


def estimate(listings_url: str, measured: int | None) -> int:
    """The requests a pull of this source is expected to make."""
    if measured:
        return measured
    return DEFAULT_REQUESTS.get(boards.kind(listings_url), OTHER_FORMAT_REQUESTS)


def cycle_budget(cycle_minutes: int) -> int:
    """The estimated requests one scheduling cycle may enqueue."""
    return int(db.get_config("ingest_requests_per_minute")) * cycle_minutes


def spent(cycle: str, cycle_start: Any) -> int:
    """The estimated requests the pulls this cycle already enqueued carry.

    Every pull the scheduler enqueues names its cycle and estimate in its
    payload. Those still queued are found through idx_tasks_status and those
    finished since the cycle began through idx_tasks_ingest_finished: 12 ms
    on production, where a scan of tasks by payload took 2.1 s."""
    row = db.query_one(
        """
        SELECT COALESCE(sum((payload->>'requests')::int), 0) AS spent FROM tasks
        WHERE kind = 'ingest_source' AND payload->>'cycle' = %(cycle)s AND payload ? 'requests'
          AND (status IN ('pending', 'running')
               OR (status IN ('done', 'failed') AND finished_at >= %(start)s))
        """,
        {"cycle": cycle, "start": cycle_start},
    )
    return int(row["spent"]) if row else 0


def take(
    due: Sequence[dict[str, Any]],
    budget: int,
    seed: str,
    room: dict[str, int] | None = None,
) -> list[tuple[dict[str, Any], int]]:
    """The due sources to enqueue this cycle, each with its estimate.

    Overdue ones first, then the rest, each group in an order shuffled by
    `seed`. Taken while the running total is under `budget`, so the last
    one may carry it over, and a pull larger than a whole cycle's budget
    still runs when it comes first. A source whose host has a request rate
    is taken only while the host has `room` left (api.hosts.room), by the
    same rule; the rest of its host's boards wait, and other hosts' boards
    still fill the budget."""
    shuffle = random.Random(seed)  # noqa: S311 - an order, not a secret
    left = dict(room or {})
    groups: list[list[dict[str, Any]]] = [[], []]
    for source in sorted(due, key=lambda row: row["name"]):
        groups[0 if source["overdue"] else 1].append(source)
    taken: list[tuple[dict[str, Any], int]] = []
    total = 0
    for group in groups:
        shuffle.shuffle(group)
        for source in group:
            if total >= budget:
                return taken
            host = pace_key(source["listings_url"])
            if host in left and left[host] <= 0:
                continue
            requests = estimate(source["listings_url"], source["pull_requests"])
            taken.append((source, requests))
            total += requests
            if host in left:
                left[host] -= requests
    return taken
