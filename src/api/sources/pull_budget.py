"""How many pulls one scheduling cycle enqueues.

A pull costs the fleet two things, and each is budgeted where it binds.

The worker time it holds a task slot for, which is what the fleet as a
whole runs out of. Each cycle enqueues pulls whose estimated seconds fit
within ingest_slot_share percent of the slot time the live workers that
claim pulls have over the cycle (`cycle_budget`), counting the pulls the
cycle already enqueued (`spent`). A pull's estimate is how long its
source's last pull held its slot, or its format's default until one is
measured. So the budget grows with every worker or slot added and is spent
by what each board really costs: a one-request Ashby board about 4 s, a
Workday tenant 42 s, an Eightfold one 390 s (production, 2026-12-13).

And the requests it makes of its host, which only the host limits. A host
with a request rate (host_requests_per_hour) takes no more than its
addresses can make at that rate over the cycle, less what its waiting
pulls will make (api.hosts.room): boards on it are pulled as often as the
host allows, never queued past it. A host without one is paced by its gap
alone (api.hosts.take).

Until 2026-12-14 one fleet-wide request count (ingest_requests_per_minute,
120) did both jobs and neither well. It priced a page of a paged board like
a whole one-request board and grew with neither the fleet nor the hosts.
With 7,545 boards it was reached in about one cycle in three, while the
fleet's ingest slots were about a fifth busy and Greenhouse, Ashby, Lever
and SmartRecruiters had never refused an address. The 5,000 boards being added would have needed 7,400
to 8,700 requests an hour of its 7,200.

Due pulls are taken overdue first (no pull within the source's cap, or the
ceiling), each group in an order shuffled afresh each cycle, so the same
sources do not always wait. The shuffle is seeded by the cycle, so every
worker running the pass in one cycle takes the same pulls in the same order
and the dedupe keys keep them to one each.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any, NamedTuple

from api import db
from api.config_keys.fetching import INGEST_SLOT_SHARE
from api.fleet import WORKER_FRESH, claims_kind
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

# Seconds a pull of each format holds its slot, until a source's own pull
# is measured: the mean of the pulls after each source's first, over the 14
# days to 2026-12-13 on production. Every other format is OTHER_FORMAT_SECONDS:
# the same mean over the 1,835 sources of every format not named here was 10.5 s.
DEFAULT_SECONDS = {
    "greenhouse": 5.0,
    "ashby": 4.0,
    "lever": 5.0,
    "workable": 43.0,
    "smartrecruiters": 19.0,
    "icims": 21.0,
    "workday": 42.0,
    "eightfold": 390.0,
}
OTHER_FORMAT_SECONDS = 10.0


class Estimate(NamedTuple):
    """What one pull is expected to cost: requests of its host, and seconds
    of a worker's task slot."""

    requests: int
    seconds: float


def estimate(listings_url: str, measured: int | None) -> int:
    """The requests a pull of this source is expected to make."""
    if measured:
        return measured
    return DEFAULT_REQUESTS.get(formats.kind(listings_url), OTHER_FORMAT_REQUESTS)


def estimate_seconds(listings_url: str, measured: float | None) -> float:
    """The seconds a pull of this source is expected to hold its slot."""
    if measured:
        return float(measured)
    return DEFAULT_SECONDS.get(formats.kind(listings_url), OTHER_FORMAT_SECONDS)


def ingest_slots() -> int:
    """The task slots of the live workers that claim pulls. A worker
    running several tasks reports its current limit (api.worker); one
    without a limit runs one task at a time."""
    row = db.query_one(
        f"""
        SELECT COALESCE(sum(COALESCE(w.task_limit, 1)), 0) AS slots FROM worker_status w
        WHERE w.last_seen > now() - %(fresh)s::interval
          AND {claims_kind("w", "'ingest_source'")}
        """,
        {"fresh": WORKER_FRESH},
    )
    return int(row["slots"]) if row else 0


def cycle_budget(cycle_minutes: int) -> float:
    """The estimated slot seconds one scheduling cycle may enqueue: the
    share of the live ingest slots' time over the cycle. No live worker
    that claims pulls, no budget: a pull would wait for nobody."""
    return ingest_slots() * cycle_minutes * 60 * INGEST_SLOT_SHARE.read() / 100


def spent(cycle: str, cycle_start: Any) -> float:
    """The estimated slot seconds the pulls this cycle already enqueued carry.

    Every pull the scheduler enqueues names its cycle and estimate in its
    payload. Those still queued are found through idx_tasks_status and those
    finished since the cycle began through idx_tasks_ingest_finished: 12 ms
    on production, where a scan of tasks by payload took 2.1 s."""
    row = db.query_one(
        """
        SELECT COALESCE(sum((payload->>'seconds')::float8), 0) AS spent FROM tasks
        WHERE kind = 'ingest_source' AND payload->>'cycle' = %(cycle)s AND payload ? 'seconds'
          AND (status IN ('pending', 'running')
               OR (status IN ('done', 'failed') AND finished_at >= %(start)s))
        """,
        {"cycle": cycle, "start": cycle_start},
    )
    return float(row["spent"]) if row else 0.0


def take(
    due: Sequence[dict[str, Any]],
    budget: float,
    seed: str,
    room: dict[str, int] | None = None,
) -> list[tuple[dict[str, Any], Estimate]]:
    """The due sources to enqueue this cycle, each with its estimate.

    Overdue ones first, then the rest, each group in an order shuffled by
    `seed`. Taken while the running total of slot seconds is under
    `budget`, so the last one may carry it over, and a pull longer than a
    whole cycle's budget still runs when it comes first. A source whose
    host has a request rate is taken only while the host has `room` left
    in requests (api.hosts.room), by the same rule; the rest of its host's
    boards wait, and other hosts' boards still fill the budget. A due row
    carries `pull_requests` and `pull_seconds`, its source's measured
    costs, either of them None until measured."""
    shuffle = random.Random(seed)  # noqa: S311 - an order, not a secret
    left = dict(room or {})
    groups: list[list[dict[str, Any]]] = [[], []]
    for source in sorted(due, key=lambda row: row["name"]):
        groups[0 if source["overdue"] else 1].append(source)
    taken: list[tuple[dict[str, Any], Estimate]] = []
    total = 0.0
    for group in groups:
        shuffle.shuffle(group)
        for source in group:
            if total >= budget:
                return taken
            host = pace_key(source["listings_url"])
            if host in left and left[host] <= 0:
                continue
            cost = Estimate(
                requests=estimate(source["listings_url"], source["pull_requests"]),
                seconds=estimate_seconds(source["listings_url"], source.get("pull_seconds")),
            )
            taken.append((source, cost))
            total += cost.seconds
            if host in left:
                left[host] -= cost.requests
    return taken
