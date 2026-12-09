"""Pace requests per upstream host and egress address.

Workers sharing an address share a `(host, egress_group)` budget. `take`
reserves its next slot, `refused` holds the address off after a 429 and may
slow it, and `succeeded` ends a refusal streak.

A refusal answers two questions, kept apart. How long to hold off: the
host's Retry-After when it says one, else a cooldown that doubles with each
refusal since the last success (`refused_streak`), up to
host_pace_cap_seconds, so an address shut out of a host is probed about
daily. And whether the address went too fast: a refusal right after the
host answered (streak 0) says it did, so the address's `slowdown` doubles,
up to SLOWEST. A refusal while the address is already held off came from
a request already in flight when the first refusal landed (a pull, or a
posting read): it neither lengthens the hold nor counts toward the streak,
unless the host's own Retry-After asks for longer, and leaves the slowdown
alone. So does one within REFUSED_MIN_SECONDS of the last doubling, after
an answer in flight ended that hold: several workers on one address could
otherwise double it four times in a second for one burst.

The slowdown is the one thing a refusal changes about how often an address
asks, and it eases with the clock: it halves every RECOVERY_HALF_LIFE
seconds after the refusal that set it (`_eased`), so an address slowed as
far as it goes is back at its configured pace within an hour, however few
requests it made meanwhile. It multiplies what spaces the address. For a
host with a request rate (below) that is the time each pull request books;
for any other host, and for posting reads, it is the gap between takes,
`_GAP`: the floor (`ingest_host_pace_seconds`) unslowed, and after one
refusal twice the floor or REFUSED_MIN_SECONDS, whichever is longer, so a
host with no floor gets a gap too. `pace_seconds` is that gap as of the
address's last take or refusal, for the admin views.

Until 2026-12-09 a refusal doubled `pace_seconds` itself, and each success
took a tenth off it. A success comes one gap after the last, so the way
back from a gap of hours took about a hundred gaps: Workable's reached
77,760 s on two addresses it was answering (2026-11-30, about nine days
back to 20 s), and Workday's 11,769 s on one address (2026-12-09), on top of
the request rate that already spaced its pulls, so 20 of 770 due Workday
pulls ran in 40 hours. Until 2026-11-30 the same number also set the hold.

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

A host can also be given a request rate (`host_requests_per_hour`, per
address). A pull of it then takes the address's time for every request it
makes, times the slowdown: `take` pushes `pulls_open_at` out by its
estimated requests, `settle` corrects that to what it made, and no pull
starts on that address before then (the claim reads it beside
`next_allowed_at`). The rate is then what spaces the host's pulls: a pull
moves `next_allowed_at` by the floor alone, so a refusal slows them once,
through the rate, not again through the gap. Posting reads keep to
`next_allowed_at` alone, the gap above, so a pull booked an hour ahead does
not starve the reads that fill in what it found. `room` keeps the scheduler
from queueing more pulls than the addresses can make at that rate. Until
2026-12-07 a slot was one take whatever it carried: a Workday pull of a
thousand pages cost the address the same second as a pull of one, so the
computed cadence (#2190) asked Workable and Workday several times what
either had served (Workable refused every address within eight hours).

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
# The share of a streak's cooldown taken off at random: a cooldown is
# between (1 - JITTER) and 1 times what the streak sets.
JITTER = 0.2
# The most refusals can slow an address: four doublings, a sixteenth of a
# host's rate (Workday's 300 pull requests an hour to about 19), and a gap
# of sixteen floors or fifteen REFUSED_MIN_SECONDS, whichever is longer
# (Workable's 20 s to 450 s). An address the host still refuses is held off
# by the cooldown instead, which climbs to the cap.
SLOWEST = 16.0
# Seconds for a slowdown to halve. Four of them take SLOWEST back to the
# configured pace in an hour; a refusal on the way doubles what is left.
RECOVERY_HALF_LIFE = 900.0


def _eased(row: str = "") -> str:
    """SQL for the address's slowdown now: what the last refusal set, halved
    for every RECOVERY_HALF_LIFE since, never under 1. Reads `%(half_life)s`.
    The exponent is bounded because power() raises on underflow."""
    return f"""GREATEST(1.0, {row}slowdown * power(2.0, -LEAST(64.0, GREATEST(0.0,
        EXTRACT(EPOCH FROM now() - COALESCE({row}slowed_at, now()))::float8
        / %(half_life)s))))"""


def _gap(slowdown: str) -> str:
    """SQL for the gap between takes at a slowdown. Reads `%(floor)s` and
    `%(min)s`."""
    return f"GREATEST(%(floor)s * {slowdown}, %(min)s * ({slowdown} - 1.0))"


_GAP = _gap(_eased())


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


def request_seconds(host: str) -> float:
    """Seconds of this host's time one request costs an address: an hour
    over the host's `host_requests_per_hour`, or 0 for a host with no rate."""
    rates = db.get_config("host_requests_per_hour") or {}
    try:
        rate = float(rates.get(host) or 0)
    except TypeError, ValueError:
        return 0.0
    return 3600.0 / rate if rate > 0 else 0.0


def take(host: str, egress: str | None = None, requests: int = 1) -> datetime.datetime | None:
    """Take this address's next slot for the host, for a pull expected to
    make `requests` requests (a host with a rate books that much of the
    address's time). None when taken; otherwise the moment the slot opens,
    for the caller to wait until."""
    return _take(host, egress or EGRESS_GROUP, read=False, requests=requests)


def take_read(host: str, egress: str | None = None) -> datetime.datetime | None:
    """Take this address's next slot for the host for a posting read, as
    `take` does, except that an open slot goes to a pull waiting on the
    host instead (_PULL_WAITING): a pull is what discovers new postings, a
    read only fills in one already found. None when taken; otherwise when
    to ask again. A read that is refused a slot must not ask the host."""
    return _take(host, egress or EGRESS_GROUP, read=True, requests=1)


def _take(host: str, egress: str, *, read: bool, requests: int) -> datetime.datetime | None:
    from api.health.evidence import WORKER_FRESH

    floor = floor_for(host)
    db.execute(
        """
        INSERT INTO host_budget (host, egress_group, pace_seconds)
        VALUES (%(h)s, %(e)s, %(floor)s)
        ON CONFLICT (host, egress_group) DO NOTHING
        """,
        {"h": host, "e": egress, "floor": floor},
    )
    per_request = request_seconds(host)
    # A pull of a host with a rate waits for, and books, the address's time
    # for its requests at the slowed rate, and keeps only the floor as its
    # gap; a read keeps to the slowed gap alone.
    rated = not read and per_request > 0
    # The slot is read and moved by the clock, not by now(): two takes of
    # one row race for its lock, and the one that waits re-reads the row the
    # other wrote. now() is when its own statement began, which can be
    # before the time the other opened the slot at, so a host with no gap
    # refused the second of two concurrent reads.
    taken = db.query_one(
        f"""
        UPDATE host_budget
           SET next_allowed_at = clock_timestamp() + make_interval(secs => CASE WHEN %(rated)s
                   THEN %(floor)s ELSE {_GAP} END),
               pulls_open_at = CASE WHEN %(rated)s
                   THEN clock_timestamp() + make_interval(
                       secs => %(requests)s * %(per_request)s * {_eased()})
                   ELSE pulls_open_at END,
               pace_seconds = {_GAP},
               updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s AND next_allowed_at <= clock_timestamp()
           AND NOT (%(rated)s AND COALESCE(pulls_open_at > clock_timestamp(), false))
           -- A read yields to a waiting pull only when this address could
           -- start one now; a pull still waiting for its time here takes nothing.
           AND NOT (%(read)s AND COALESCE(pulls_open_at <= now(), true) AND {_PULL_WAITING})
        RETURNING next_allowed_at
        """,
        {
            "h": host,
            "e": egress,
            "read": read,
            "rated": rated,
            "fresh": WORKER_FRESH,
            "requests": max(1, requests),
            "per_request": per_request,
            "floor": floor,
            "min": REFUSED_MIN_SECONDS,
            "half_life": RECOVERY_HALF_LIFE,
        },
    )
    if taken:
        return None
    row = db.query_one(
        "SELECT GREATEST(next_allowed_at, CASE WHEN %s THEN pulls_open_at END) AS opens "
        "FROM host_budget WHERE host = %s AND egress_group = %s",
        (rated, host, egress),
    )
    if row and row["opens"] > datetime.datetime.now(datetime.UTC):
        return row["opens"]
    # Open, but a pull waiting on the host has it.
    return soon()


def settle(host: str, charged: int, made: int, egress: str | None = None) -> None:
    """Book this address's time for what a pull really asked a host with a
    rate: its slot was taken for `charged` requests (the estimate), and it
    made `made`. More pushes the next pull back by the difference at the
    address's slowed rate; fewer gives it back, never before now."""
    per_request = request_seconds(host)
    if not per_request or made == max(1, charged):
        return
    db.execute(
        f"""
        UPDATE host_budget
           SET pulls_open_at = GREATEST(
                   LEAST(now(), pulls_open_at),
                   pulls_open_at + make_interval(secs => %(delta)s * {_eased()})),
               updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s AND pulls_open_at IS NOT NULL
        """,
        {
            "h": host,
            "e": egress or EGRESS_GROUP,
            "delta": (made - max(1, charged)) * per_request,
            "half_life": RECOVERY_HALF_LIFE,
        },
    )


def room(cycle_minutes: int) -> dict[str, int]:
    """For each host with a request rate, the requests the scheduler may
    still queue for it this cycle: what its addresses can make at that rate
    over the cycle, less what pulls already waiting for it are estimated to
    make. An address counts while a live worker on it claims ingest and the
    host is not holding it off, at its slowed rate; one held off drains
    nothing.

    The queue then never holds much more than a cycle of a host's requests,
    so a pull waits for the host's rate about a cycle at most, and a board
    the rate cannot reach as often as its interval asks is pulled less often
    rather than queued for days. Before, all 738 Workday boards could be
    queued at once (790 pulls waiting on 2026-12-07)."""
    from api.health.evidence import WORKER_FRESH

    rates = db.get_config("host_requests_per_hour") or {}
    rated = {str(h): float(r) for h, r in rates.items() if r}
    if not rated:
        return {}
    from api import pull_cadence

    open_addresses = db.query(
        f"""
        WITH addresses AS (
            SELECT DISTINCT COALESCE(w.egress_group, w.name) AS egress
            FROM worker_status w
            WHERE w.last_seen > now() - %(fresh)s::interval
              AND (cardinality(w.kinds) = 0 OR 'ingest_source' = ANY(w.kinds))
              AND NOT ('ingest_source' = ANY(w.excluded_kinds)))
        SELECT h.host,
               (SELECT COALESCE(sum(CASE WHEN b.held_until > now() THEN 0
                                         ELSE 1.0 / {_eased("b.")} END), 0)
                  FROM addresses a
                  LEFT JOIN host_budget b ON b.host = h.host AND b.egress_group = a.egress
               )::float8 AS open
        FROM unnest(%(hosts)s::text[]) AS h(host)
        """,
        {"fresh": WORKER_FRESH, "hosts": list(rated), "half_life": RECOVERY_HALF_LIFE},
    )
    # What each waiting pull will make: its scheduler's estimate, or, for a
    # pull someone asked for (or one queued before estimates rode in the
    # payload), its source's own, as the pull itself will be charged.
    queued: dict[str, int] = dict.fromkeys(rated, 0)
    for t in db.query(
        """
        SELECT t.payload->>'host' AS host, (t.payload->>'requests')::int AS requests,
               s.listings_url, s.pull_requests
        FROM tasks t LEFT JOIN sources s ON s.name = t.payload->>'source'
        WHERE t.status = 'pending' AND t.kind = 'ingest_source'
          AND t.payload->>'host' = ANY(%s)
        """,
        (list(rated),),
    ):
        queued[t["host"]] += t["requests"] or (
            pull_cadence.estimate(t["listings_url"], t["pull_requests"]) if t["listings_url"] else 1
        )
    return {
        r["host"]: max(
            0, int(rated[r["host"]] * r["open"] * cycle_minutes / 60) - queued[r["host"]]
        )
        for r in open_addresses
    }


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
    """The host said too many: hold this address off for the host's
    Retry-After, or else for a cooldown doubled by each refusal since the
    last success, neither past the cap; and double the address's slowdown
    when the host had been answering. A refusal while the address is
    already held off changes nothing but the count, unless its Retry-After
    asks to wait past the hold. The expressions read the row as it was
    before this refusal. Returns when the address opens again."""
    asked = "LEAST(%(cap)s, COALESCE(%(retry)s, 0))"
    cooldown = f"""GREATEST({asked},
                     LEAST(%(cap)s, %(min)s * power(2, LEAST(refused_streak, 30))) * %(jitter)s)"""
    held = "COALESCE(held_until > now(), false)"
    # Too fast: the host had answered, the address is not held off, and the
    # last doubling is older than a request that was in flight when it landed.
    slows = f"""(refused_streak = 0 AND NOT {held}
                 AND COALESCE(slowed_at <= now() - make_interval(secs => %(min)s), true))"""
    slower = f"LEAST(%(slowest)s, {_eased()} * 2.0)"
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
               slowdown = CASE WHEN {slows} THEN {slower} ELSE slowdown END,
               slowed_at = CASE WHEN {slows} THEN now() ELSE slowed_at END,
               pace_seconds = CASE WHEN {slows} THEN {_gap(slower)} ELSE pace_seconds END,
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
            "jitter": 1.0 - random.uniform(0.0, JITTER),  # noqa: S311 - probe jitter
            "floor": floor_for(host),
            "slowest": SLOWEST,
            "half_life": RECOVERY_HALF_LIFE,
        },
    )
    if row:
        return row["next_allowed_at"]
    cap_seconds = float(db.get_config("host_pace_cap_seconds"))
    return datetime.datetime.now(datetime.UTC) + datetime.timedelta(
        seconds=min(cap_seconds, max(retry_after or 0.0, REFUSED_MIN_SECONDS))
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
    """The host answered: the refusal streak and its hold end. The slowdown
    is left to ease with the clock (`_eased`): a success comes one gap after
    the last, so easing per success is slowest exactly when the gap is long."""
    db.execute(
        """
        UPDATE host_budget
           SET refused_streak = 0, held_until = NULL, ok = ok + 1, updated_at = now()
         WHERE host = %(h)s AND egress_group = %(e)s
        """,
        {"h": host, "e": egress or EGRESS_GROUP},
    )
