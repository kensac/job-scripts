"""A host's request rate per address (host_requests_per_hour): a pull books
the address's time for every request it makes and is settled against what
it made, reads keep to the gap, and the scheduler queues no more than the
addresses can make (api.hosts)."""

from __future__ import annotations

import datetime

import pytest
import requests

from api import db, hosts, worker
from api.health.queue import _detect_queue
from api.sources import pull_budget
from core.fetching import client
from core.fetching.boards import formats
from tasks import ingest
from tasks.runtime import Deferred
from tests.config_support import write_config
from tests.factories.sources import make_source
from tests.factories.workers import make_worker

WORKDAY = "myworkdayjobs.com"
LISTINGS = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Ext/jobs"


@pytest.fixture(autouse=True)
def _rate(monkeypatch):
    monkeypatch.setattr(hosts, "JITTER", 0.0)
    # 360 an hour: each request costs an address ten seconds of the host.
    write_config("host_requests_per_hour", {WORKDAY: 360})
    write_config("ingest_host_pace_seconds", {WORKDAY: 1})


def _in(column: str, egress: str, host: str = WORKDAY) -> float:
    row = db.query_one(
        f"SELECT {column} AS at FROM host_budget WHERE host = %s AND egress_group = %s",
        (host, egress),
    )
    assert row is not None and row["at"] is not None
    return (row["at"] - datetime.datetime.now(datetime.UTC)).total_seconds()


def _gap_passes(egress: str) -> None:
    db.execute(
        "UPDATE host_budget SET next_allowed_at = now() - interval '1 second' "
        "WHERE host = %s AND egress_group = %s",
        (WORKDAY, egress),
    )


def test_a_pull_books_the_address_for_every_request_it_makes():
    assert hosts.take(WORKDAY, "a", requests=28) is None
    assert _in("pulls_open_at", "a") == pytest.approx(280, abs=2)
    # The gap between takes is the floor's, as before.
    assert _in("next_allowed_at", "a") == pytest.approx(1, abs=1)
    # No other pull from this address until those requests are paid for,
    # and it is told when that is.
    _gap_passes("a")
    opens = hosts.take(WORKDAY, "a", requests=1)
    assert opens is not None
    assert (opens - datetime.datetime.now(datetime.UTC)).total_seconds() == pytest.approx(
        280, abs=2
    )
    # Another address keeps its own clock.
    assert hosts.take(WORKDAY, "b", requests=5) is None


def test_a_read_keeps_to_the_gap_while_pulls_are_booked():
    """A pull booked far ahead must not starve the reads that fill in the
    postings it found, so a read waits for the gap only, and does not yield
    to a waiting pull that this address cannot start yet."""
    db.execute(
        "INSERT INTO worker_status (name, last_seen, egress_group) VALUES ('w1', now(), 'a')"
    )
    db.execute(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending')",
        (db.jsonb({"source": "wd_acme", "host": WORKDAY}),),
    )
    assert hosts.take(WORKDAY, "a", requests=100) is None
    _gap_passes("a")
    assert hosts.take_read(WORKDAY, "a") is None
    assert _in("pulls_open_at", "a") == pytest.approx(1000, abs=2)
    # Once a pull could start here, a read leaves the slot to it.
    db.execute("UPDATE host_budget SET pulls_open_at = now() - interval '1 second'")
    _gap_passes("a")
    assert hosts.take_read(WORKDAY, "a") is not None
    assert hosts.take(WORKDAY, "a", requests=1) is None


def test_the_claim_skips_a_pull_this_address_has_no_time_for():
    db.execute(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending')",
        (db.jsonb({"source": "wd_acme", "host": WORKDAY}),),
    )
    db.execute(
        "INSERT INTO host_budget (host, egress_group, next_allowed_at, pulls_open_at) "
        "VALUES (%s, %s, now() - interval '1 second', now() + interval '5 minutes')",
        (WORKDAY, hosts.EGRESS_GROUP),
    )
    assert worker._claim_task() is None
    db.execute("UPDATE host_budget SET pulls_open_at = now() - interval '1 second'")
    claimed = worker._claim_task()
    assert claimed is not None and claimed["payload"]["source"] == "wd_acme"


def test_a_host_with_no_rate_is_spaced_by_its_gap_alone():
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    assert hosts.take("apply.workable.com", "a", requests=50) is None
    assert _in("next_allowed_at", "a", "apply.workable.com") == pytest.approx(20, abs=2)
    row = db.query_one(
        "SELECT pulls_open_at FROM host_budget "
        "WHERE host = 'apply.workable.com' AND egress_group = 'a'"
    )
    assert row is not None and row["pulls_open_at"] is None
    hosts.settle("apply.workable.com", 50, 500, "a")
    assert _in("next_allowed_at", "a", "apply.workable.com") == pytest.approx(20, abs=2)


def test_a_pull_is_settled_against_the_requests_it_made():
    hosts.take(WORKDAY, "a", requests=10)
    hosts.settle(WORKDAY, 10, 40, "a")
    assert _in("pulls_open_at", "a") == pytest.approx(400, abs=2)
    # Fewer than charged gives the difference back, never before now.
    hosts.settle(WORKDAY, 40, 10, "a")
    assert _in("pulls_open_at", "a") == pytest.approx(100, abs=2)
    hosts.settle(WORKDAY, 1000, 0, "a")
    assert _in("pulls_open_at", "a") == pytest.approx(0, abs=2)


def test_a_settlement_never_gives_back_a_refusals_hold():
    hosts.take(WORKDAY, "a", requests=100)
    hosts.refused(WORKDAY, "a", retry_after=3000)
    hosts.settle(WORKDAY, 100, 1, "a")
    # The hold is next_allowed_at's, which a settlement never touches.
    assert _in("next_allowed_at", "a") == pytest.approx(3000, abs=5)
    assert hosts.take(WORKDAY, "a") is not None


def _clock_passes(egress: str, seconds: float) -> None:
    """`seconds` go by since the address was last slowed, and what it booked
    and its hold run out."""
    db.execute(
        "UPDATE host_budget SET slowed_at = slowed_at - make_interval(secs => %s), "
        "next_allowed_at = now() - interval '1 second', "
        "pulls_open_at = now() - interval '1 second', held_until = NULL "
        "WHERE host = %s AND egress_group = %s",
        (seconds, WORKDAY, egress),
    )


def _slowdown(egress: str) -> float:
    return db.query_one(
        "SELECT slowdown FROM host_budget WHERE host = %s AND egress_group = %s",
        (WORKDAY, egress),
    )["slowdown"]


def test_a_refusal_slows_a_rated_hosts_pulls_through_the_rate_alone():
    """Refused right after an answer, the address books each request at
    half the rate, and the gap a pull keeps stays the floor: one slowing,
    not a doubled gap on top of the rate (11,769 s on one address, 2026-12-09)."""
    assert hosts.take(WORKDAY, "a", requests=1) is None
    hosts.succeeded(WORKDAY, "a")
    hosts.refused(WORKDAY, "a")
    assert _slowdown("a") == 2
    _clock_passes("a", 0)
    assert hosts.take(WORKDAY, "a", requests=10) is None
    assert _in("pulls_open_at", "a") == pytest.approx(200, abs=2)
    assert _in("next_allowed_at", "a") == pytest.approx(1, abs=1)
    # A posting read keeps the slowed gap: twice the floor, or the first
    # refusal's 30 s where that is longer.
    db.execute("UPDATE host_budget SET next_allowed_at = now() - interval '1 second'")
    assert hosts.take_read(WORKDAY, "a") is None
    assert _in("next_allowed_at", "a") == pytest.approx(30, abs=2)
    # An answer, then a refusal of a request already in flight: no second slowing.
    hosts.succeeded(WORKDAY, "a")
    hosts.refused(WORKDAY, "a")
    assert _slowdown("a") == 2
    # Another address keeps the configured rate.
    assert hosts.take(WORKDAY, "b", requests=10) is None
    assert _in("pulls_open_at", "b") == pytest.approx(100, abs=2)


def test_a_slowed_rate_is_back_to_the_configured_one_within_the_hour():
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, slowdown, slowed_at, ok) "
        "VALUES (%s, 'a', 11769, %s, now(), 200)",
        (WORKDAY, hosts.SLOWEST),
    )
    booked = []
    for minutes in (0, 15, 30, 45, 60):
        _clock_passes("a", 0 if minutes == 0 else 15 * 60)
        assert hosts.take(WORKDAY, "a", requests=10) is None
        booked.append(_in("pulls_open_at", "a"))
        # The gap a pull keeps is the floor throughout.
        assert _in("next_allowed_at", "a") == pytest.approx(1, abs=1)
    assert booked == pytest.approx([1600, 800, 400, 200, 100], abs=2)
    # A settlement books what the pull made beyond its estimate at the
    # rate the address has now.
    hosts.settle(WORKDAY, 10, 20, "a")
    assert _in("pulls_open_at", "a") == pytest.approx(200, abs=2)


def test_a_blocked_address_is_held_as_before_and_slowed_once():
    """Refused and never answered (two datacenter addresses against Workday): the
    hold climbs with the streak to the cap, so the address is probed about
    daily; the refusals after the first say nothing about its rate."""
    write_config("host_pace_cap_seconds", 86400)
    hosts.take(WORKDAY, "dc")
    holds = []
    for _ in range(15):
        db.execute(
            "UPDATE host_budget SET next_allowed_at = now() - interval '1 second', "
            "held_until = now() - interval '1 second' WHERE host = %s AND egress_group = 'dc'",
            (WORKDAY,),
        )
        hosts.refused(WORKDAY, "dc")
        holds.append(_in("held_until", "dc"))
    assert holds == pytest.approx(
        [min(86400, hosts.REFUSED_MIN_SECONDS * 2**n) for n in range(15)], abs=5
    )
    row = db.query_one(
        "SELECT ok, refused, refused_streak, slowdown FROM host_budget "
        "WHERE host = %s AND egress_group = 'dc'",
        (WORKDAY,),
    )
    assert row["refused_streak"] == 15 and hosts.blocked(row["ok"], row["refused"])
    # Only the first refusal could say the address went too fast.
    assert row["slowdown"] == 2
    assert hosts.take(WORKDAY, "dc") is not None


def _pending(source: str, requests: int | None, host: str = WORKDAY) -> None:
    payload = {"source": source, "host": host}
    if requests is not None:
        payload["requests"] = requests
    db.execute(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending')",
        (db.jsonb(payload),),
    )


def test_room_is_what_open_addresses_make_in_a_cycle_less_what_waits():
    make_worker("w1", egress="a")
    make_worker("w2", egress="b")
    make_worker("w3", egress="c")
    # A worker that claims no ingest drains nothing.
    make_worker("api-only", egress="d", excluded=["ingest_source"])
    # Held off the host: drains nothing until the hold ends.
    hosts.take(WORKDAY, "c")
    hosts.refused(WORKDAY, "c")
    _pending("wd_one", 100)
    _pending("wd_two", None)  # a pull someone asked for counts one request
    _pending("gh", 50, host="boards-api.greenhouse.io")
    # Two open addresses at 360 an hour over a 60-minute cycle, less 101.
    assert hosts.room(60) == {WORKDAY: 2 * 360 - 101}
    assert hosts.room(30) == {WORKDAY: 360 - 101}
    # An address slowed to half the rate drains half as much.
    hosts.take(WORKDAY, "b")
    db.execute(
        "UPDATE host_budget SET slowdown = 2, slowed_at = now() "
        "WHERE host = %s AND egress_group = 'b'",
        (WORKDAY,),
    )
    assert hosts.room(60) == {WORKDAY: 360 + 180 - 101}
    db.execute("UPDATE host_budget SET slowdown = 1 WHERE egress_group = 'b'")
    _pending("wd_big", 5000)
    assert hosts.room(60) == {WORKDAY: 0}
    write_config("host_requests_per_hour", {})
    assert hosts.room(60) == {}


def test_the_cycle_takes_a_rated_hosts_boards_only_while_it_has_room():
    due = [
        {
            "name": f"wd{i}",
            "listings_url": f"https://t{i}.wd5.myworkdayjobs.com/wday/cxs/t{i}/Ext/jobs",
            "pull_requests": 30,
            "overdue": False,
        }
        for i in range(10)
    ] + [
        {
            "name": f"gh{i}",
            "listings_url": f"https://boards-api.greenhouse.io/v1/boards/g{i}/jobs",
            "pull_requests": 1,
            "overdue": False,
        }
        for i in range(5)
    ]
    taken = pull_budget.take(due, budget=10_000, seed="2026-12-07T05:00", room={WORKDAY: 70})
    names = [source["name"] for source, _ in taken]
    # 70 requests of room: two pulls of 30, and a third that carries it over.
    assert sum(name.startswith("wd") for name in names) == 3
    # Other hosts' boards still fill the budget.
    assert sum(name.startswith("gh") for name in names) == 5
    assert pull_budget.take(due, 10_000, "s", room={WORKDAY: 0}) == [
        (source, cost)
        for source, cost in pull_budget.take(due, 10_000, "s")
        if source["name"][:2] == "gh"
    ]


@pytest.mark.asyncio
async def test_a_pull_takes_its_estimate_and_settles_what_it_made(monkeypatch):
    make_source("wd_acme")
    db.execute("UPDATE sources SET listings_url = %s WHERE name = 'wd_acme'", (LISTINGS,))
    task_id = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'running') "
        "RETURNING id",
        (db.jsonb({"source": "wd_acme", "host": WORKDAY, "requests": 2}),),
    )["id"]
    write_config("ingest_host_pace_seconds", {})
    charged: list[float] = []

    def read(url, company, **_):
        charged.append(_in("pulls_open_at", hosts.EGRESS_GROUP))
        for page in range(6):
            client.pace(url, f"{url}?offset={page * 20}")
        return []

    monkeypatch.setattr(formats, "fetch_listings", read)
    await ingest.handle_ingest_source(
        task_id, {"source": "wd_acme", "host": WORKDAY, "requests": 2}
    )
    # The slot was taken for the scheduler's estimate of 2 requests, then
    # settled for the 6 the pull made.
    assert charged == [pytest.approx(20, abs=2)]
    assert _in("pulls_open_at", hosts.EGRESS_GROUP) == pytest.approx(60, abs=3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "raised"), [(429, Deferred), (500, requests.HTTPError), (None, None)]
)
async def test_a_pull_that_ends_early_is_settled_for_what_it_made(monkeypatch, status, raised):
    """Refused, failed or stopped after 60 of the 100 requests it was charged
    for, a pull books the address 60 requests' time, at the unslowed rate."""
    make_source("wd_acme")
    db.execute("UPDATE sources SET listings_url = %s WHERE name = 'wd_acme'", (LISTINGS,))

    def end_early(url, company, **_):
        for page in range(60):
            client.pace(url, f"offset={page}")
        if status is None:
            raise ingest.PullStopped("wd_acme")
        response = requests.Response()
        response.status_code = status
        raise requests.HTTPError(response=response)

    # The requests are counted, not spaced: the floor would sleep a second each.
    write_config("ingest_host_pace_seconds", {})
    monkeypatch.setattr(formats, "fetch_listings", end_early)
    payload = {"source": "wd_acme", "host": WORKDAY, "requests": 100}
    if raised is None:
        await ingest.handle_ingest_source(1, payload)
    else:
        with pytest.raises(raised):
            await ingest.handle_ingest_source(1, payload)
    assert _in("pulls_open_at", hosts.EGRESS_GROUP) == pytest.approx(600, abs=5)


def test_the_scheduler_queues_a_rated_host_no_faster_than_its_addresses_drain():
    write_config("ingest_interval_minutes", 60)
    write_config("host_requests_per_hour", {WORKDAY: 100})
    for n in range(10):
        db.execute(
            "INSERT INTO sources (name, listings_url, pull_requests, ingest_interval_hours) "
            "VALUES (%s, %s, 30, 24)",
            (f"wd{n}", f"https://t{n}.wd5.myworkdayjobs.com/wday/cxs/t{n}/Ext/jobs"),
        )
    db.execute(
        "INSERT INTO sources (name, listings_url, ingest_interval_hours) "
        "VALUES ('quiet', 'https://quiet.test/jobs.json', 24)"
    )

    def queued() -> list[str]:
        return sorted(
            row["payload"]["source"]
            for row in db.query(
                "SELECT payload FROM tasks WHERE kind = 'ingest_source' AND status = 'pending'"
            )
        )

    # No live worker takes pulls: nothing is queued, for any host.
    worker.schedule_ingest_cycle()
    assert queued() == []

    # One address at 100 an hour: four pulls of 30 (the last carries it over),
    # and the other host's board goes on.
    make_worker("w1", egress="a")
    db.execute("DELETE FROM tasks")
    worker.schedule_ingest_cycle()
    assert len([name for name in queued() if name.startswith("wd")]) == 4
    assert "quiet" in queued()
    # Run again while those wait: the room is spent, nothing more is added.
    worker.schedule_ingest_cycle()
    assert len([name for name in queued() if name.startswith("wd")]) == 4


def test_pulls_overdue_behind_a_rate_say_so_and_name_no_hold():
    write_config("ingest_overdue_hours", 6)
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) VALUES "
        "('ingest_source', %s, 'pending', now() - interval '8 hours')",
        (db.jsonb({"source": "wd_acme", "host": WORKDAY}),),
    )
    hosts.take(WORKDAY, "a", requests=5000)
    alerts = [a for a in _detect_queue() if a["kind"] == "ingest_pulls_overdue"]
    assert len(alerts) == 1 and alerts[0]["detail"]["held"] == []
    assert "host_requests_per_hour" in alerts[0]["message"]
