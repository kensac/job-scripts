"""A refusal hold ends: refusals that arrive while an address is held off do
not restart it, an answered read ends the streak, and a pull due behind a
hold that does not end is reported per host (api.hosts, api.health.queue)."""

from __future__ import annotations

import datetime

import pytest

from api import db, hosts, worker
from api.ai import verdicts
from api.health import subjects
from api.health.queue import _detect_queue
from tests.config_support import write_config
from tests.factories import f as f

WORKDAY = "myworkdayjobs.com"
POSTING = "https://acme.wd5.myworkdayjobs.com/Ext/job/NY/Engineer_1"


@pytest.fixture(autouse=True)
def _no_jitter(monkeypatch):
    monkeypatch.setattr(hosts, "JITTER", 0.0)


def _row(egress=None):
    return db.query_one(
        "SELECT next_allowed_at, held_until, refused_streak, refused, pace_seconds "
        "FROM host_budget WHERE host = %s AND egress_group = %s",
        (WORKDAY, egress or hosts.EGRESS_GROUP),
    )


def _seconds_until(moment):
    return (moment - datetime.datetime.now(datetime.UTC)).total_seconds()


def _pending_pull(source, *, due_hours_ago=0):
    return db.query_one(
        "INSERT INTO tasks (kind, payload, status, created_at) VALUES "
        "('ingest_source', %s, 'pending', now() - make_interval(hours => %s)) RETURNING id",
        (db.jsonb({"source": source, "host": WORKDAY}), due_hours_ago),
    )["id"]


def test_refusals_while_held_neither_extend_the_hold_nor_raise_the_streak():
    """The 2026-12-01 deadlock: every address held for a day, and each posting
    read refused in that day restarted the day."""
    write_config("host_pace_cap_seconds", 86400)
    hosts.take(WORKDAY)
    hosts.refused(WORKDAY)
    first = _row()
    assert first["refused_streak"] == 1
    assert _seconds_until(first["held_until"]) == pytest.approx(30, abs=5)
    for _ in range(50):
        hosts.refused(WORKDAY)
    after = _row()
    assert after["refused"] == 51
    assert after["refused_streak"] == 1
    assert after["held_until"] == first["held_until"]
    assert after["next_allowed_at"] == first["next_allowed_at"]
    assert after["pace_seconds"] == first["pace_seconds"]


def test_a_pull_held_behind_a_long_streak_is_claimed_once_the_hold_ends(f):
    """The regression end to end: a capped hold, reads refused all through it,
    and the pull is claimed when the hold runs out rather than a day after
    the last read."""
    write_config("host_pace_cap_seconds", 86400)
    f.make_source("acme")
    task = _pending_pull("acme")
    db.execute(
        "INSERT INTO host_budget (host, egress_group, pace_seconds, refused_streak, refused, ok, "
        "next_allowed_at, held_until) VALUES (%s, %s, 30, 40, 40, 100, "
        "now() + interval '1 hour', now() + interval '1 hour')",
        (WORKDAY, hosts.EGRESS_GROUP),
    )
    for _ in range(5):
        hosts.refused(WORKDAY)
    assert worker._claim_task() is None
    held = _row()
    assert _seconds_until(held["next_allowed_at"]) == pytest.approx(3600, abs=60)
    db.execute(
        "UPDATE host_budget SET next_allowed_at = now() - interval '1 second', "
        "held_until = now() - interval '1 second'"
    )
    claimed = worker._claim_task()
    assert claimed is not None and claimed["id"] == task


def test_a_longer_retry_after_extends_a_hold_and_a_shorter_one_does_not():
    write_config("host_pace_cap_seconds", 86400)
    hosts.take(WORKDAY)
    hosts.refused(WORKDAY)
    hosts.refused(WORKDAY, retry_after=5)
    assert _seconds_until(_row()["held_until"]) == pytest.approx(30, abs=5)
    hosts.refused(WORKDAY, retry_after=600)
    row = _row()
    assert _seconds_until(row["held_until"]) == pytest.approx(600, abs=5)
    assert _seconds_until(row["next_allowed_at"]) == pytest.approx(600, abs=5)
    assert row["refused_streak"] == 1


def test_a_cooldown_is_jittered_below_what_the_streak_sets(monkeypatch):
    monkeypatch.setattr(hosts, "JITTER", 0.2)
    write_config("host_pace_cap_seconds", 86400)
    holds = []
    for egress in [f"addr-{n}" for n in range(12)]:
        hosts.take(WORKDAY, egress)
        db.execute(
            "UPDATE host_budget SET refused_streak = 10 WHERE host = %s AND egress_group = %s",
            (WORKDAY, egress),
        )
        hosts.refused(WORKDAY, egress)
        holds.append(_seconds_until(_row(egress)["held_until"]))
    full = hosts.REFUSED_MIN_SECONDS * 2**10
    assert all(0.8 * full - 5 <= h <= full + 5 for h in holds)
    assert max(holds) - min(holds) > 1


def test_a_refusal_holds_only_its_own_address(f, monkeypatch):
    f.make_source("acme")
    task = _pending_pull("acme")
    hosts.take(WORKDAY, "blocked")
    hosts.refused(WORKDAY, "blocked")
    monkeypatch.setattr(hosts, "EGRESS_GROUP", "blocked")
    assert worker._claim_task() is None
    monkeypatch.setattr(hosts, "EGRESS_GROUP", "open")
    assert worker._claim_task()["id"] == task
    assert (
        db.query_one(
            "SELECT 1 FROM host_budget WHERE host = %s AND egress_group = 'open' "
            "AND next_allowed_at > now()",
            (WORKDAY,),
        )
        is None
    )


@pytest.mark.asyncio
async def test_posting_reads_report_refusals_and_answers(monkeypatch):
    """A read on an open slot that is refused starts a hold like a pull's
    refusal; one that is answered ends the streak, so the next refusal starts
    again at the first cooldown. (A read while held does not ask the host:
    tests/test_read_slots.py.)"""
    from api import fetching
    from core.fetching.ats import resolvers
    from core.fetching.ats.common import AtsResult, Status

    async def no_browser(url):
        raise AssertionError("a refused read must not go on to the browser")

    monkeypatch.setattr(fetching, "fetch_page", no_browser)
    write_config("host_pace_cap_seconds", 86400)
    hosts.take(WORKDAY)
    db.execute(
        "UPDATE host_budget SET refused_streak = 20, next_allowed_at = now() - interval '1 second'"
    )
    text = "Senior engineer. " * 40
    monkeypatch.setattr(resolvers, "resolve", lambda url: AtsResult(Status.OK, text, "workday"))
    page, _ = await verdicts.refresh_content(POSTING)
    assert page == text
    answered = _row()
    assert answered["refused_streak"] == 0 and answered["held_until"] is None

    db.execute("UPDATE host_budget SET next_allowed_at = now() - interval '1 second'")
    monkeypatch.setattr(resolvers, "resolve", lambda url: AtsResult(Status.REFUSED))
    assert await verdicts.refresh_content(POSTING) == (None, None)
    refused = _row()
    assert refused["refused_streak"] == 1
    assert _seconds_until(refused["held_until"]) == pytest.approx(hosts.REFUSED_MIN_SECONDS, abs=5)


def test_pulls_overdue_behind_a_hold_alert_per_host_with_the_hold():
    write_config("ingest_overdue_hours", 6)
    _pending_pull("old-a", due_hours_ago=30)
    _pending_pull("old-b", due_hours_ago=8)
    _pending_pull("fresh", due_hours_ago=1)
    # A deferred pull is due from its not_before, not from when it was made.
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at, not_before) VALUES "
        "('ingest_source', %s, 'pending', now() - interval '3 days', now() - interval '1 hour')",
        (db.jsonb({"source": "deferred", "host": WORKDAY}),),
    )
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) VALUES "
        "('ingest_source', %s, 'pending', now() - interval '9 hours')",
        (db.jsonb({"source": "gh", "host": "boards-api.greenhouse.io"}),),
    )
    db.execute(
        "INSERT INTO host_budget (host, egress_group, refused_streak, next_allowed_at, "
        "held_until) VALUES (%s, 'addr-1', 1586, now() + interval '20 hours', "
        "now() + interval '20 hours')",
        (WORKDAY,),
    )
    alerts = {a["subject"]: a for a in _detect_queue() if a["kind"] == "ingest_pulls_overdue"}
    assert set(alerts) == {WORKDAY, "boards-api.greenhouse.io"}
    workday = alerts[WORKDAY]
    assert workday["severity"] == "critical"
    assert workday["detail"]["pending"] == 2
    assert workday["detail"]["oldest_hours"] == pytest.approx(30, abs=0.1)
    assert [(h["address"], h["refused_streak"]) for h in workday["detail"]["held"]] == [
        ("addr-1", 1586)
    ]
    assert "addr-1" in workday["message"]
    assert alerts["boards-api.greenhouse.io"]["detail"]["held"] == []
    assert subjects.subject_kind_for("ingest_pulls_overdue") == subjects.SUBJECT_HOST
