"""How many pulls one scheduling cycle enqueues.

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
from typing import Any

from api import db
from api.config_keys.fetching import INGEST_REQUESTS_PER_MINUTE
from core.fetching.boards import formats
from core.fetching.hosts import pace_key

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


def estimate(listings_url: str, measured: int | None) -> int:
    """The requests a pull of this source is expected to make."""
    if measured:
        return measured
    return DEFAULT_REQUESTS.get(formats.kind(listings_url), OTHER_FORMAT_REQUESTS)


def cycle_budget(cycle_minutes: int) -> int:
    """The estimated requests one scheduling cycle may enqueue."""
    return INGEST_REQUESTS_PER_MINUTE.read() * cycle_minutes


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
