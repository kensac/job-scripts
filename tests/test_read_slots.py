"""Posting reads take a slot from the budget pulls take theirs from, never ask
a host this address is held off, and yield an open slot to a waiting pull
(api.hosts.take_read)."""

from __future__ import annotations

import asyncio
import time

import pytest

from api import db, hosts, page_refresh
from core.fetching.ats import resolvers
from core.fetching.ats.common import AtsResult, Status
from core.fetching.boards import formats
from core.fetching.posting import JobPosting
from tasks import ingest
from tests.config_support import write_config
from tests.factories.sources import make_source
from tests.factories.tasks import make_task

WORKDAY = "myworkdayjobs.com"
POSTING = "https://acme.wd5.myworkdayjobs.com/Ext/job/NY/Engineer_1"
TEXT = "Senior engineer. " * 40


@pytest.fixture(autouse=True)
def _no_jitter(monkeypatch):
    monkeypatch.setattr(hosts, "JITTER", 0.0)
    # The gap alone: a host's request rate books pulls apart from it
    # (tests/test_host_request_rate.py).
    write_config("host_requests_per_hour", {})


def _open_slot(pace_seconds: float = 60.0) -> None:
    hosts.take(WORKDAY)
    db.execute(
        "UPDATE host_budget SET next_allowed_at = now() - interval '1 second', "
        "pace_seconds = %s WHERE host = %s",
        (pace_seconds, WORKDAY),
    )


def _live_ingest_worker(egress: str | None = None) -> None:
    db.execute(
        "INSERT INTO worker_status (name, last_seen, egress_group) VALUES ('w1', now(), %s)",
        (egress or hosts.EGRESS_GROUP,),
    )


def _pending_pull(**payload) -> int:
    row = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('ingest_source', %s, 'pending') "
        "RETURNING id",
        (db.jsonb({"source": "wd_acme", "host": WORKDAY, **payload}),),
    )
    assert row is not None
    return row["id"]


def _asked(monkeypatch) -> list[str]:
    asked: list[str] = []

    def resolve(url):
        asked.append(url)
        return AtsResult(Status.OK, TEXT, "workday")

    monkeypatch.setattr(resolvers, "resolve", resolve)
    return asked


def test_a_read_on_a_held_host_does_not_ask_it(monkeypatch):
    """The 2026-12-06 stall: reads kept asking Workday while every address was
    held, and their 429s renewed each hold as it lapsed."""
    asked = _asked(monkeypatch)
    write_config("host_pace_cap_seconds", 86400)
    hosts.take(WORKDAY)
    hosts.refused(WORKDAY)
    before = db.query_one("SELECT * FROM host_budget WHERE host = %s", (WORKDAY,))

    deferred: list[int] = []
    result = asyncio.run(
        page_refresh.refresh_content(POSTING, on_deferred=lambda: deferred.append(1))
    )

    assert result == (None, None)
    assert asked == [] and deferred == [1]
    assert db.query_one("SELECT * FROM host_budget WHERE host = %s", (WORKDAY,)) == before
    assert not db.query_one("SELECT 1 FROM page_fetches"), "a deferred read is not a failure"


def test_reads_and_pulls_share_one_pace(monkeypatch):
    asked = _asked(monkeypatch)
    _open_slot()
    page, _ = asyncio.run(page_refresh.refresh_content(POSTING))
    assert page == TEXT and len(asked) == 1
    # The read took the slot: a pull on this address waits out the pace.
    opens = hosts.take(WORKDAY)
    assert opens is not None and hosts.take_read(WORKDAY) is not None

    _open_slot()
    assert hosts.take(WORKDAY) is None, "a pull takes the open slot"
    assert asyncio.run(page_refresh.refresh_content(POSTING)) == (None, None)
    assert len(asked) == 1, "and the read after it waits out the pace"


def test_a_pull_gets_the_slot_while_reads_wait(monkeypatch):
    asked = _asked(monkeypatch)
    _live_ingest_worker()
    _pending_pull()
    _open_slot()

    assert asyncio.run(page_refresh.refresh_content(POSTING)) == (None, None)
    assert asked == [], "the open slot is the waiting pull's"
    assert hosts.take(WORKDAY) is None, "and the pull takes it"


def test_a_read_does_not_wait_on_a_pull_this_address_cannot_take(monkeypatch):
    """No live ingest worker on this address, a pull this address was refused,
    or one deferred: none of them is waiting here, so the read goes ahead."""
    _asked(monkeypatch)
    _pending_pull()
    _open_slot()
    assert hosts.take_read(WORKDAY) is None, "no worker on this address claims ingest"

    _live_ingest_worker()
    db.execute("DELETE FROM tasks")
    _pending_pull(refused_by=[hosts.EGRESS_GROUP])
    db.execute(
        "INSERT INTO tasks (kind, payload, status, not_before) VALUES "
        "('ingest_source', %s, 'pending', now() + interval '1 hour')",
        (db.jsonb({"source": "wd_later", "host": WORKDAY}),),
    )
    _open_slot()
    assert hosts.take_read(WORKDAY) is None


def test_ingest_counts_a_deferred_read_apart_from_a_failed_one(monkeypatch):
    """A pull caching its postings' pages behind other pulls of the host
    records them as deferred, not as failed fetches the fleet's
    worker_fetches_failing reads as a blocked address."""
    asked = _asked(monkeypatch)
    make_source("wd_acme")
    posting = JobPosting(
        company="Acme",
        locations=["Remote"],
        title="Engineer",
        url=POSTING,
        terms=[],
        active=True,
        date_posted=int(time.time()),
        raw_url="",
    )
    monkeypatch.setattr(formats, "fetch_listings", lambda url, company=None, **_: [posting])
    _live_ingest_worker()
    _pending_pull(source="wd_other")
    task_id = make_task("ingest_source", {"source": "wd_acme"}, status="running")

    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "wd_acme"}))

    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert asked == []
    assert (progress["deferred"], progress["fetch_failed"]) == (1, 0)
