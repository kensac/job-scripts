"""api.hosts and the claim path around it: a pace per host per address that
the fleet learns from refusals, and a pull that waits without failing."""

from __future__ import annotations

import datetime
import email.utils

import pytest
import requests

from api import db, hosts, worker
from api.health.fleet import _detect_fleet
from tasks import ingest
from tasks.runtime import Deferred
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config
from tests.factories import f as f


@pytest.fixture(autouse=True)
def _no_jitter(monkeypatch):
    """Cooldowns at exactly what the streak sets; the jitter has its own test.
    The gap alone: a host's request rate spaces its pulls apart from it
    (tests/test_host_request_rate.py)."""
    monkeypatch.setattr(hosts, "JITTER", 0.0)
    write_config("host_requests_per_hour", {})


def _budget(host, egress):
    return db.query_one(
        "SELECT pace_seconds, next_allowed_at, ok, refused, refused_streak, held_until, "
        "slowdown FROM host_budget WHERE host = %s AND egress_group = %s",
        (host, egress),
    )


def _clock_passes(host, egress, seconds):
    """`seconds` go by since the address was last slowed, and its gap ends."""
    db.execute(
        "UPDATE host_budget SET slowed_at = slowed_at - make_interval(secs => %s), "
        "next_allowed_at = now() - interval '1 second' WHERE host = %s AND egress_group = %s",
        (seconds, host, egress),
    )


def _hold_ends(host, egress):
    """The hold the last refusal set runs out, as it would with time."""
    db.execute(
        "UPDATE host_budget SET next_allowed_at = now() - interval '1 second', "
        "held_until = now() - interval '1 second' WHERE host = %s AND egress_group = %s",
        (host, egress),
    )


def test_a_platform_is_one_pace_key_whichever_host_it_serves_from():
    from core.fetching.hosts import pace_key

    boeing = "https://boeing.wd1.myworkdayjobs.com/wday/cxs/boeing/jobs"
    nvidia = "https://nvidia.wd5.myworkdayjobs.com/en-US/jobs/job/engineer/apply"
    northrop = "https://jobs.northropgrumman.com/api/pcsx/search?domain=ngc.com"
    caci = "https://caci.eightfold.ai/api/pcsx/search?domain=caci.com"
    microsoft = "https://apply.careers.microsoft.com/api/apply/v2/jobs?domain=microsoft.com"

    assert pace_key(boeing) == pace_key(nvidia) == "myworkdayjobs.com"
    # One WAF fronts every Eightfold tenant, so a pull's budget row is the key
    # its pages wait on, not the tenant's own host.
    assert pace_key(northrop) == pace_key(caci) == pace_key(microsoft) == "eightfold.ai"
    for greenhouse in (
        "https://job-boards.greenhouse.io/x/jobs/1",
        "https://boards.greenhouse.io/x/jobs/1",
        "https://boards-api.greenhouse.io/v1/boards/x/jobs",
    ):
        assert pace_key(greenhouse) == "boards-api.greenhouse.io"
    assert pace_key("https://jobs.lever.co/x/1") == "jobs.lever.co"
    assert pace_key("https://API.ashbyhq.com:443/posting-api/job-board/acme") == ("api.ashbyhq.com")
    write_config("ingest_host_pace_seconds", {"myworkdayjobs.com": 1})
    assert hosts.take(pace_key(boeing), "shared-address") is None
    assert hosts.take(pace_key(nvidia), "shared-address") is not None


def test_a_slot_is_taken_once_per_gap_and_the_gap_learns():
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    # Unpaced host: every take succeeds, nothing waits.
    assert hosts.take("api.ashbyhq.com", "a") is None
    assert hosts.take("api.ashbyhq.com", "a") is None
    # Paced host: the first take opens a 20 s gap; the second waits for it.
    assert hosts.take("apply.workable.com", "a") is None
    opens = hosts.take("apply.workable.com", "a")
    assert opens is not None and opens > datetime.datetime.now(datetime.UTC)
    # Another address has its own clock.
    assert hosts.take("apply.workable.com", "b") is None
    # A refusal after an answer doubles the gap and holds the address off.
    # Answers alone do not narrow it; the clock does, never below the floor.
    hosts.refused("apply.workable.com", "a")
    assert _budget("apply.workable.com", "a")["pace_seconds"] == 40
    for _ in range(30):
        hosts.succeeded("apply.workable.com", "a")
    _clock_passes("apply.workable.com", "a", 2 * 3600)
    assert hosts.take("apply.workable.com", "a") is None
    b = _budget("apply.workable.com", "a")
    assert b["pace_seconds"] == 20 and b["ok"] == 30 and b["refused"] == 1
    assert _closed_for("apply.workable.com", "a") == pytest.approx(20, abs=2)
    # An unpaced host that gets refused starts at the minimum gap, capped.
    hosts.refused("api.ashbyhq.com", "a")
    assert _budget("api.ashbyhq.com", "a")["pace_seconds"] == hosts.REFUSED_MIN_SECONDS
    # Refused again and again with no answer between, each time the hold had
    # run out: the hold climbs to the cap, and the spacing stays what the
    # first refusal made it.
    write_config("host_pace_cap_seconds", 900)
    for _ in range(10):
        _hold_ends("api.ashbyhq.com", "a")
        hosts.refused("api.ashbyhq.com", "a")
    assert _closed_for("api.ashbyhq.com", "a") == pytest.approx(900, abs=5)
    assert _budget("api.ashbyhq.com", "a")["pace_seconds"] == hosts.REFUSED_MIN_SECONDS


def _closed_for(host, egress):
    b = _budget(host, egress)
    return (b["next_allowed_at"] - datetime.datetime.now(datetime.UTC)).total_seconds()


def test_refusals_without_a_success_climb_to_the_cap_and_a_success_resets_them():
    """A host shut out keeps being probed about daily, and its spacing is the
    one it had when the refusals began; once it answers it is paced as
    before, not after waiting out every gap the refusals grew."""
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    write_config("host_pace_cap_seconds", 86400)
    hosts.take("apply.workable.com", "a")
    for n in range(1, 20):
        _hold_ends("apply.workable.com", "a")
        hosts.refused("apply.workable.com", "a")
        expected = min(86400, hosts.REFUSED_MIN_SECONDS * 2 ** (n - 1))
        assert _closed_for("apply.workable.com", "a") == pytest.approx(expected, abs=5)
    blocked = _budget("apply.workable.com", "a")
    assert blocked["pace_seconds"] == 40 and blocked["slowdown"] == 2
    assert blocked["refused_streak"] == 19 and hosts.blocked(blocked["ok"], blocked["refused"])

    hosts.succeeded("apply.workable.com", "a")
    assert _budget("apply.workable.com", "a")["refused_streak"] == 0
    _hold_ends("apply.workable.com", "a")
    hosts.refused("apply.workable.com", "a")
    assert _closed_for("apply.workable.com", "a") == pytest.approx(hosts.REFUSED_MIN_SECONDS, abs=5)


def test_a_host_that_wants_wider_spacing_gets_it():
    """Refused after answering, again and again: the spacing keeps doubling,
    up to SLOWEST times the floor, until the host stops refusing."""
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    hosts.take("apply.workable.com", "a")
    paces, expected, slowdown = [], [], 1.0
    for _ in range(6):
        hosts.succeeded("apply.workable.com", "a")
        hosts.refused("apply.workable.com", "a")
        paces.append(_budget("apply.workable.com", "a")["pace_seconds"])
        _clock_passes("apply.workable.com", "a", 60)
        slowdown = min(hosts.SLOWEST, slowdown * 2)
        expected.append(max(20 * slowdown, hosts.REFUSED_MIN_SECONDS * (slowdown - 1)))
        # A minute eases each slowdown a little before the next refusal.
        slowdown *= 2 ** (-60 / hosts.RECOVERY_HALF_LIFE)
    assert paces == pytest.approx(expected, rel=1e-3)
    # Sixteen floors, or fifteen first-refusal gaps where that is longer.
    assert paces[-1] == pytest.approx(450)


def test_refusals_of_requests_in_flight_slow_an_address_once():
    """A burst of refusals from one address's workers, an answer between
    them ending each hold, is one signal that the address went too fast."""
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    hosts.take("apply.workable.com", "a")
    for _ in range(5):
        hosts.refused("apply.workable.com", "a")
        hosts.succeeded("apply.workable.com", "a")
    b = _budget("apply.workable.com", "a")
    assert b["slowdown"] == 2 and b["pace_seconds"] == 40 and b["refused"] == 5


def test_an_address_slowed_as_far_as_it_goes_is_back_at_its_pace_within_the_hour():
    """The 2026-12-09 shape: a gap of hours on an address the host answers.
    The way back is the clock's, not one step per success a gap apart."""
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, slowdown, slowed_at, ok) "
        "VALUES ('apply.workable.com', 'a', 11769, %s, now(), 500)",
        (hosts.SLOWEST,),
    )
    gaps = []
    for minutes in (0, 15, 30, 45, 60):
        _clock_passes("apply.workable.com", "a", 0 if minutes == 0 else 15 * 60)
        assert hosts.take("apply.workable.com", "a") is None
        gaps.append(_closed_for("apply.workable.com", "a"))
    # The slowdown halves every quarter hour, 16 to 1, and the gap with it:
    # REFUSED_MIN_SECONDS * (slowdown - 1) while that is over the floor's
    # multiple, and the floor itself at the hour.
    assert gaps == pytest.approx([450, 210, 90, 40, 20], abs=2)


def test_a_retry_after_holds_off_no_longer_than_the_cap():
    write_config("host_pace_cap_seconds", 900)
    hosts.take("apply.workable.com", "a")
    hosts.refused("apply.workable.com", "a", retry_after=10**9)
    assert _closed_for("apply.workable.com", "a") == pytest.approx(900, abs=5)


def test_a_retry_after_sets_the_cooldown_and_not_the_spacing():
    write_config("ingest_host_pace_seconds", {"apply.workable.com": 20})
    hosts.take("apply.workable.com", "a")
    hosts.refused("apply.workable.com", "a", retry_after=600)
    assert _closed_for("apply.workable.com", "a") == pytest.approx(600, abs=5)
    # The host asked for one wait, not for every later pull to wait as long.
    assert _budget("apply.workable.com", "a")["pace_seconds"] == 40


@pytest.mark.parametrize(
    ("header", "seconds"),
    [("120", 120.0), ("0", 0.0), ("soon", None), ("inf", None), (None, None)],
)
def test_retry_after_reads_seconds(header, seconds):
    response = requests.Response()
    if header is not None:
        response.headers["Retry-After"] = header
    assert hosts.retry_after(response) == seconds


def test_retry_after_reads_an_http_date():
    response = requests.Response()
    when = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=300)
    response.headers["Retry-After"] = email.utils.format_datetime(when, usegmt=True)
    assert hosts.retry_after(response) == pytest.approx(300, abs=5)


def test_the_claim_skips_a_throttled_host_and_a_task_that_is_not_due(f):
    f.make_source("wb")
    db.execute(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending')",
        (db.jsonb({"source": "wb", "host": "apply.workable.com"}),),
    )
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, next_allowed_at) "
        "VALUES ('apply.workable.com', %s, 20, now() + interval '1 minute')",
        (hosts.EGRESS_GROUP,),
    )
    assert worker._claim_task() is None
    db.execute("UPDATE host_budget SET next_allowed_at = now() - interval '1 second'")
    claimed = worker._claim_task()
    assert claimed is not None and claimed["payload"]["source"] == "wb"
    db.execute(
        "UPDATE tasks SET status = 'pending', not_before = now() + interval '1 minute' "
        "WHERE id = %s",
        (claimed["id"],),
    )
    assert worker._claim_task() is None
    db.execute(
        "UPDATE tasks SET not_before = now() - interval '1 second' WHERE id = %s", (claimed["id"],)
    )
    assert worker._claim_task() is not None


def test_a_deferred_pull_waits_behind_pulls_made_after_it(f):
    """A refused pull is due again in seconds. Counted from its creation it was
    the oldest again and took every slot the host opened."""
    for name in ("old", "young"):
        f.make_source(name)
    refused = db.query_one(
        "INSERT INTO tasks (kind, payload, status, created_at, not_before) "
        "VALUES ('ingest_source', %s, 'pending', now() - interval '2 days', "
        "now() - interval '1 second') RETURNING id",
        (db.jsonb({"source": "old", "host": "myworkdayjobs.com"}),),
    )["id"]
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) "
        "VALUES ('ingest_source', %s, 'pending', now() - interval '1 day')",
        (db.jsonb({"source": "young", "host": "myworkdayjobs.com"}),),
    )
    assert worker._claim_task()["payload"]["source"] == "young"
    assert worker._claim_task()["id"] == refused


@pytest.mark.asyncio
async def test_a_deferred_pull_goes_back_to_pending_without_an_attempt(monkeypatch):
    opens = datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)

    async def wait(task_id, payload):
        raise Deferred(opens)

    monkeypatch.setitem(worker.HANDLERS, "ingest_source", wait)
    task_id = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', '{\"source\": \"x\"}', 'pending') "
        "RETURNING id"
    )["id"]
    assert await worker.run_once() is True
    row = db.query_one(
        "SELECT status, attempts, not_before, worker FROM tasks WHERE id = %s", (task_id,)
    )
    assert row["status"] == "pending" and row["attempts"] == 0 and row["worker"] is None
    assert abs((row["not_before"] - opens).total_seconds()) < 1


@pytest.mark.asyncio
async def test_a_deferral_does_not_requeue_the_run_that_took_the_claim(monkeypatch):
    """A worker can re-claim its own reaped task under the same name; the
    attempt count is what tells the two runs apart."""
    opens = datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)

    async def reclaimed_then_deferred(task_id, payload):
        db.execute("UPDATE tasks SET attempts = attempts + 1 WHERE id = %s", (task_id,))
        raise Deferred(opens)

    monkeypatch.setitem(worker.HANDLERS, "ingest_source", reclaimed_then_deferred)
    task_id = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending') "
        "RETURNING id",
        (db.jsonb({"source": "x"}),),
    )["id"]
    assert await worker.run_once() is True
    row = db.query_one("SELECT status, attempts, worker FROM tasks WHERE id = %s", (task_id,))
    assert row["status"] == "running" and row["attempts"] == 2
    assert row["worker"] == worker.WORKER_NAME


@pytest.mark.asyncio
async def test_a_429_from_the_board_defers_the_pull_and_teaches_the_budget(monkeypatch, f):
    f.make_source("wb")
    db.execute(
        "UPDATE sources SET listings_url = 'https://apply.workable.com/api/v3/accounts/wb/jobs' "
        "WHERE name = 'wb'"
    )
    task_id = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'running') RETURNING id",
        (db.jsonb({"source": "wb", "host": "apply.workable.com"}),),
    )["id"]
    resp = requests.Response()
    resp.status_code = 429

    def refuse(url, company, **_):
        raise requests.HTTPError("429 Client Error", response=resp)

    from core.fetching.boards import formats

    monkeypatch.setattr(formats, "fetch_listings", refuse)
    with pytest.raises(Deferred) as excinfo:
        await ingest.handle_ingest_source(task_id, {"source": "wb"})
    b = _budget("apply.workable.com", hosts.EGRESS_GROUP)
    # The seeded floor for Workable is 20 s, so the first refusal doubles it.
    assert b["refused"] == 1 and b["pace_seconds"] == 40
    # This address's slot is closed for its gap, but the pull itself comes
    # back within seconds so an open address can take it.
    assert b["next_allowed_at"] > excinfo.value.not_before
    assert (excinfo.value.not_before - datetime.datetime.now(datetime.UTC)).total_seconds() < 10


@pytest.mark.asyncio
async def test_a_waf_challenge_is_a_refusal_not_a_failed_pull(monkeypatch, f):
    """Eightfold's answer once an address asked too much, 2026-10-05: 405 from
    CloudFront with x-amzn-waf-action: captcha. A failure would count toward
    switching the board off; a refusal defers the pull and widens the gap."""
    f.make_source("ngc")
    db.execute(
        "UPDATE sources SET listings_url = "
        "'https://jobs.northropgrumman.com/api/pcsx/search?domain=ngc.com' WHERE name = 'ngc'"
    )
    task_id = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'running') RETURNING id",
        (db.jsonb({"source": "ngc", "host": "eightfold.ai"}),),
    )["id"]
    resp = requests.Response()
    resp.status_code = 405
    resp.headers["x-amzn-waf-action"] = "captcha"

    def challenge(url, company, **_):
        raise requests.HTTPError("405 Client Error", response=resp)

    from core.fetching.boards import formats

    monkeypatch.setattr(formats, "fetch_listings", challenge)
    with pytest.raises(Deferred):
        await ingest.handle_ingest_source(task_id, {"source": "ngc"})
    # The WAF fronts every tenant, so the refusal widens the gap they share.
    assert _budget("eightfold.ai", hosts.EGRESS_GROUP)["refused"] == 1
    assert _budget("jobs.northropgrumman.com", hosts.EGRESS_GROUP) is None


def test_an_idle_worker_beside_only_throttled_or_deferred_work_is_not_stalled(f):
    write_config("queue_stall_minutes", 1)
    write_config("fleet_mode", "on")
    db.execute(
        "INSERT INTO worker_status (name, egress_group, last_seen, current_task_id) "
        "VALUES ('w1', 'w1', now(), NULL)"
    )
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at, not_before) VALUES "
        "('ingest_source', %s, 'pending', now() - interval '30 minutes', now() + interval '10 minutes')",
        (db.jsonb({"source": "a", "host": "h1"}),),
    )
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) VALUES "
        "('ingest_source', %s, 'pending', now() - interval '30 minutes')",
        (db.jsonb({"source": "b", "host": "apply.workable.com"}),),
    )
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, next_allowed_at) "
        "VALUES ('apply.workable.com', 'w1', 20, now() + interval '10 minutes')"
    )
    assert not [a for a in _detect_fleet() if a["kind"] == "queue_stalled"]
    db.execute("UPDATE host_budget SET next_allowed_at = now() - interval '1 second'")
    assert [a["subject"] for a in _detect_fleet() if a["kind"] == "queue_stalled"] == ["w1"]


def test_the_admin_view_carries_the_budgets_and_the_pulls_waiting_per_host(client, admin_headers):
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, next_allowed_at, refused) "
        "VALUES ('apply.workable.com', 'host-a', 40, now() + interval '30 seconds', 2)"
    )
    for name, host, ahead in (
        ("a", "apply.workable.com", 30),
        ("b", "apply.workable.com", 90),
        ("c", "api.lever.co", 10),
    ):
        db.execute(
            "INSERT INTO tasks (kind, payload, status, not_before) VALUES "
            "('ingest_source', %s, 'pending', now() + make_interval(secs => %s))",
            (db.jsonb({"source": name, "host": host}), ahead),
        )
    body = client.get("/v1/admin/host-budgets", headers=admin_headers).json()
    (row,) = body["budgets"]
    assert row["host"] == "apply.workable.com" and row["closed"] is True and row["refused"] == 2
    waiting = {d["host"]: d["count"] for d in body["deferred"]}
    assert waiting == {"apply.workable.com": 2, "api.lever.co": 1}


def test_an_address_refused_with_nothing_accepted_is_blocked_and_alerts():
    write_config("fleet_mode", "on")
    assert not hosts.blocked(0, 2) and not hosts.blocked(1, 50) and hosts.blocked(0, 3)
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, ok, refused) VALUES "
        "('apply.workable.com', 'host-a', 160, 0, 4), ('apply.workable.com', 'host-b', 20, 9, 0), "
        "('api.lever.co', 'host-a', 30, 0, 1)"
    )
    alerts = [a for a in _detect_fleet() if a["kind"] == "address_blocked_by_host"]
    assert [(a["subject"], a["detail"]["addresses"]) for a in alerts] == [
        ("apply.workable.com", ["host-a"])
    ]


def test_a_take_that_waited_on_another_reads_the_slot_by_the_clock():
    """Two reads of a host with no gap race for its row. The one that waits
    re-reads the slot the other opened, which is later than its own
    statement's now(): compared with now() it was refused, and the content
    backfill read one of its two pages."""
    import threading
    import time

    from core.pool import pool

    assert hosts.take_read("gapless.test", "a") is None
    got: list[object] = []
    reader = threading.Thread(target=lambda: got.append(hosts.take_read("gapless.test", "a")))
    with pool.connection() as holder:
        holder.execute(
            "SELECT 1 FROM host_budget WHERE host = 'gapless.test' AND egress_group = 'a' "
            "FOR UPDATE"
        )
        reader.start()
        deadline = time.monotonic() + 10
        while not db.query_one(
            "SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
            (holder.info.backend_pid,),
        ):
            assert reader.is_alive() and time.monotonic() < deadline
            time.sleep(0.02)
        # The other take opens the slot now, after the waiting one began.
        holder.execute(
            "UPDATE host_budget SET next_allowed_at = clock_timestamp() "
            "WHERE host = 'gapless.test' AND egress_group = 'a'"
        )
    reader.join(10)
    assert got == [None]
