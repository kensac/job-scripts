"""Pace requests per upstream host and egress address.

Workers sharing an address share a `(host, egress_group)` budget. `take`
reserves its next slot, `refused` holds the address off after a 429, and
`succeeded` reduces the gap toward the `ingest_host_pace_seconds` floor in
app_config.

A refusal answers two questions, kept apart. How long to hold off: a
cooldown that doubles with each refusal since the last success
(`refused_streak`), up to host_pace_cap_seconds, so an address shut out of a
host is probed about daily; or the host's Retry-After when it asks for longer,
honoured up to `RETRY_AFTER_MAX_SECONDS`. A Retry-After is one refusal's
word, and a day-long one parked every address: on 2026-12-06 Workable
refused each of four addresses once, each was held for the 24-hour cap from
that single refusal, and 123 Workable pulls waited behind addresses Workable
was answering again within hours. Past an hour, only further refusals (the
streak) hold an address off for longer. And how far apart to space pulls: a refusal right after the host
answered (streak 0) says the address went too fast, so the spacing doubles;
a refusal while it is already held off says nothing more about the rate and
leaves the spacing alone. Until 2026-11-30 one number did both: Workable's
gap reached 77,760 s on two addresses that it was answering, and since each
success gave back a tenth of a gap that had to be waited out first, the way
back to 20 s was about nine days.
A refusal that arrives while the address is already held off came from a
request already in flight when the first refusal landed (a pull, or a
posting read). It neither lengthens the hold nor counts toward the
streak, unless the host's own Retry-After asks for longer.

Posting reads take a slot too (`take_read`), from the same budget, and
yield it to a pull waiting on the host. Until 2026-12-06 they took none:
after #2161 ended the day-long holds, reads still asked Workday while every
address was held, drew 429s that renewed each hold as it lapsed (streaks
climbing again within the hour, pace 60 to 108 s), and the 735 due Workday
pulls, which respect the hold, started none in 20 minutes. Before #2161
each refusal while held restarted a cap-long hold: posting reads kept every
Workday address held for a day at a time from 2026-12-01, the refusal
streaks reached 1,873, and the only thing that resets a streak, an
accepted pull, could not be claimed while the hold lasted, so 739 Workday
pulls waited five days.

An accepted posting read is an answer too (`succeeded`): it ends the
streak, so an address the host is answering is never held for a day.
Each cooldown the streak sets is shortened by up to `JITTER` at random, so
addresses held off together do not all probe the host in the same second.

An unconfigured host starts without a gap. The host key comes from
`core.fetching.hosts.pace_key`; `JOBTRACKER_EGRESS_GROUP` names the shared
address, with the worker name as fallback.
"""

from __future__ import annotations

import datetime
import email.utils
import math
import os
import random
import socket
from typing import Any

from api import db

EGRESS_GROUP = (
    os.environ.get("JOBTRACKER_EGRESS_GROUP")
    or os.environ.get("JOBTRACKER_WORKER_NAME")
    or socket.gethostname()
)

# The first refusal's cooldown, doubled by each further one before a success.
# No cooldown grows past host_pace_cap_seconds in app_config.
REFUSED_MIN_SECONDS = 30.0
# The longest hold a host's Retry-After sets by itself. A longer hold is
# earned by the streak, one refusal at a time.
RETRY_AFTER_MAX_SECONDS = 3600.0
# The share of a streak's cooldown taken off at random: a cooldown is
# between (1 - JITTER) and 1 times what the streak sets.
JITTER = 0.2
# How much of the gap a success gives back. 0.9 takes a 30 s gap to under
# 5 s in twenty good pulls and never below the floor.
DECAY = 0.9


def floor_for(host: str) -> float:
    limits = db.get_config("ingest_host_pace_seconds") or {}
    try:
        return float(limits.get(host) or 0)
    except TypeError, ValueError:
        return 0.0


# A pull this address could claim for the host: pending, due, and not one
# this address was refused (tasks.ingest.refused_here), while a worker on
# this address that claims ingest is alive to take it. Reads yield to one.
_PULL_WAITING = """
    EXISTS (
      SELECT 1 FROM tasks t
      WHERE t.status = 'pending' AND t.kind = 'ingest_source'
        AND t.payload->>'host' = %(h)s
        AND (t.not_before IS NULL OR t.not_before <= now())
        AND NOT (COALESCE(t.payload->'refused_by', '[]'::jsonb) ? %(e)s))
    AND EXISTS (
      SELECT 1 FROM worker_status w
      WHERE COALESCE(w.egress_group, w.name) = %(e)s
        AND w.last_seen > now() - %(fresh)s::interval
        AND (cardinality(w.kinds) = 0 OR 'ingest_source' = ANY(w.kinds))
        AND NOT ('ingest_source' = ANY(w.excluded_kinds)))"""


def take(host: str, egress: str | None = None) -> datetime.datetime | None:
    """Take this address's next slot for the host. None when taken; otherwise
    the moment the slot opens, for the caller to wait until."""
    return _take(host, egress or EGRESS_GROUP, read=False)


def take_read(host: str, egress: str | None = None) -> datetime.datetime | None:
    """Take this address's next slot for the host for a posting read, as
    `take` does, except that an open slot goes to a pull waiting on the
    host instead (_PULL_WAITING): a pull is what discovers new postings, a
    read only fills in one already found. None when taken; otherwise when
    to ask again. A read that is refused a slot must not ask the host."""
    return _take(host, egress or EGRESS_GROUP, read=True)


def _take(host: str, egress: str, *, read: bool) -> datetime.datetime | None:
    from api.health.evidence import WORKER_FRESH

    floor = floor_for(host)
    db.execute(
        """
        INSERT INTO host_budget (host, egress_group, pace_seconds)
        VALUES (%(h)s, %(e)s, %(floor)s)
        ON CONFLICT (host, egress_group) DO UPDATE
            SET pace_seconds = GREATEST(host_budget.pace_seconds, %(floor)s)
        """,
        {"h": host, "e": egress, "floor": floor},
    )
    taken = db.query_one(
        f"""
        UPDATE host_budget
           SET next_allowed_at = now() + make_interval(secs => pace_seconds), updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s AND next_allowed_at <= now()
           AND NOT (%(read)s AND {_PULL_WAITING})
        RETURNING next_allowed_at
        """,
        {"h": host, "e": egress, "read": read, "fresh": WORKER_FRESH},
    )
    if taken:
        return None
    row = db.query_one(
        "SELECT next_allowed_at FROM host_budget WHERE host = %s AND egress_group = %s",
        (host, egress),
    )
    if row and row["next_allowed_at"] > datetime.datetime.now(datetime.UTC):
        return row["next_allowed_at"]
    # Open, but a pull waiting on the host has it.
    return soon()


def retry_after(response: Any) -> float | None:
    """The seconds a refusal's Retry-After header asks for, as a number of
    seconds or an HTTP date; None when it names neither."""
    value = (getattr(response, "headers", None) or {}).get("Retry-After")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        pass
    else:
        return max(0.0, seconds) if math.isfinite(seconds) else None
    try:
        when = email.utils.parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.UTC)
    return max(0.0, (when - datetime.datetime.now(datetime.UTC)).total_seconds())


def refused(
    host: str, egress: str | None = None, retry_after: float | None = None
) -> datetime.datetime:
    """The host said too many: hold this address off for a cooldown
    doubled by each refusal since the last success, or for the host's
    Retry-After (at most RETRY_AFTER_MAX_SECONDS) when longer, neither past
    the cap; and double the spacing of later
    pulls when the host had been answering. A refusal while the address is
    already held off changes nothing but the count, unless its Retry-After
    asks to wait past the hold. The expressions read the row as it was
    before this refusal. Returns when the address opens again."""
    asked = "LEAST(%(cap)s, %(retry_max)s, COALESCE(%(retry)s, 0))"
    cooldown = f"""GREATEST({asked},
                     LEAST(%(cap)s, %(min)s * power(2, LEAST(refused_streak, 30))) * %(jitter)s)"""
    held = "COALESCE(held_until > now(), false)"
    row = db.query_one(
        f"""
        UPDATE host_budget
           SET next_allowed_at = CASE WHEN {held}
                    THEN GREATEST(next_allowed_at, now() + make_interval(secs => {asked}))
                    ELSE GREATEST(next_allowed_at, now() + make_interval(secs => {cooldown}))
                    END,
               held_until = CASE WHEN {held}
                    THEN GREATEST(held_until, now() + make_interval(secs => {asked}))
                    ELSE now() + make_interval(secs => {cooldown}) END,
               pace_seconds = CASE WHEN refused_streak = 0 AND NOT {held}
                                   THEN LEAST(%(cap)s, GREATEST(pace_seconds * 2, %(min)s))
                                   ELSE pace_seconds END,
               refused_streak = refused_streak + CASE WHEN {held} THEN 0 ELSE 1 END,
               refused = refused + 1, updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s
        RETURNING next_allowed_at
        """,
        {
            "h": host,
            "e": egress or EGRESS_GROUP,
            "cap": float(db.get_config("host_pace_cap_seconds")),
            "min": REFUSED_MIN_SECONDS,
            "retry": retry_after,
            "retry_max": RETRY_AFTER_MAX_SECONDS,
            "jitter": 1.0 - random.uniform(0.0, JITTER),  # noqa: S311 - probe jitter
        },
    )
    if row:
        return row["next_allowed_at"]
    cap_seconds = float(db.get_config("host_pace_cap_seconds"))
    return datetime.datetime.now(datetime.UTC) + datetime.timedelta(
        seconds=min(
            cap_seconds,
            max(min(retry_after or 0.0, RETRY_AFTER_MAX_SECONDS), REFUSED_MIN_SECONDS),
        )
    )


# A refusal count with no success behind it is a block, not a pace: one
# address was 0 for 18 against Workable while four other addresses were 15 for 15.
BLOCKED_AFTER = 3
# How long a refused pull waits before any open address may take it.
REQUEUE_SECONDS = 5.0


def soon() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=REQUEUE_SECONDS)


def blocked(ok: int, refused: int) -> bool:
    """Refused repeatedly with nothing ever accepted: the address is shut out
    of the host, and no gap will open it. Its cooldown climbs with its streak
    to the cap, so the address probes about daily and a lifted block shows as
    ok > 0."""
    return ok == 0 and refused >= BLOCKED_AFTER


def succeeded(host: str, egress: str | None = None) -> None:
    db.execute(
        """
        UPDATE host_budget
           SET pace_seconds = GREATEST(%(floor)s, pace_seconds * %(decay)s),
               refused_streak = 0, held_until = NULL, ok = ok + 1, updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s
        """,
        {"h": host, "e": egress or EGRESS_GROUP, "floor": floor_for(host), "decay": DECAY},
    )
