"""How often each source is pulled.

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

How many of the pulls due one scheduling cycle enqueues is api.pull_budget,
which reads the requests `record_pull` stores.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from api import db
from api.config import legacy_get_config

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
        target=int(legacy_get_config("ingest_target_hours")),
        ceiling=int(legacy_get_config("ingest_ceiling_hours")),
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
