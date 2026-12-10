"""Each source's pull interval is computed from what its pulls see, capped by
the source and the ceiling, and each cycle schedules within a request budget
(api.pull_cadence)."""

from __future__ import annotations

import asyncio
import datetime
import importlib.util
import os
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from api import db, pull_cadence, queue, worker
from api.ai import verdicts
from core.fetching import boards
from core.fetching import client as fetch_client
from core.fetching.posting import JobPosting
from tasks import ingest
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config
from tests.factories import f as f

_MIGRATION = (
    Path(__file__).parents[1] / "alembic" / "versions" / "afcfe7d614a5_source_pull_cadence.py"
)


def _source(name: str, *, interval: int | None = None, cap: int | None = None, requests=None):
    db.execute(
        "INSERT INTO sources (name, listings_url, pull_interval_hours, pull_cap_hours, "
        "pull_requests, ingest_interval_hours) VALUES (%s, %s, %s, %s, %s, 24)",
        (name, f"https://{name}.test/jobs.json", interval, cap, requests),
    )


def _pulled(source: str, hours_ago: float, status: str = "done") -> None:
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at, finished_at) VALUES "
        "('ingest_source', %s, %s, now() - make_interval(secs => %s), "
        "now() - make_interval(secs => %s))",
        (db.jsonb({"source": source}), status, hours_ago * 3600, hours_ago * 3600),
    )


def _queued() -> dict[str, dict]:
    return {
        row["payload"]["source"]: row["payload"]
        for row in db.query(
            "SELECT payload FROM tasks WHERE kind = 'ingest_source' AND status = 'pending'"
        )
    }


def _interval(source: str) -> int | None:
    row = db.query_one("SELECT pull_interval_hours FROM sources WHERE name = %s", (source,))
    assert row is not None
    return row["pull_interval_hours"]


# ---------------------------------------------------------------------------
# The computed interval


def test_the_interval_doubles_after_a_quiet_pull_and_resets_on_a_change():
    cadence = pull_cadence.Cadence(target=3, ceiling=12)
    hours, seen = None, []
    for _ in range(4):
        hours = cadence.after_pull(hours, changed=False, complete=True)
        seen.append(hours)
    assert seen == [6, 12, 12, 12]
    assert cadence.after_pull(12, changed=True, complete=True) == 3
    # A partial pull cannot say nothing changed: the interval stays.
    assert cadence.after_pull(6, changed=False, complete=False) == 6
    # A partial pull that saw a change still resets.
    assert cadence.after_pull(12, changed=True, complete=False) == 3


def test_the_interval_read_is_inside_the_current_settings_and_the_cap():
    cadence = pull_cadence.Cadence(target=3, ceiling=12)
    assert cadence.interval(None, None) == 3, "never computed reads as the target"
    assert cadence.interval(1, None) == 3, "a target raised since lifts it"
    assert cadence.interval(48, None) == 12, "a ceiling lowered since bounds it"
    assert cadence.interval(12, 4) == 4, "the source's cap wins"
    assert cadence.interval(None, 1) == 1, "an hourly cap stays hourly"
    assert cadence.interval(6, 24) == 6, "a cap above the interval changes nothing"


def _quiet_then_new(monkeypatch, postings: list[list[JobPosting]]) -> None:
    def fetch_listings(url, company=None, **_):
        # Three requests, two distinct: a pager re-asking a page adds nothing.
        for request in ("page=1", "page=2", "page=2"):
            fetch_client.pace(url, f"{url}?{request}")
        return postings.pop(0)

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(boards, "fetch_listings", fetch_listings)
    monkeypatch.setattr(verdicts, "refresh_content", no_fetch)


def _posting(n: int) -> JobPosting:
    return JobPosting(
        company="Acme",
        locations=["Remote"],
        title=f"Engineer {n}",
        url=f"https://cadence.test/jobs/{n}",
        terms=[],
        active=True,
        date_posted=0,
        raw_url="",
    )


def test_a_pull_records_its_requests_and_moves_the_interval(monkeypatch, f):
    """End to end through the ingest handler: the first pull sees postings
    appear and sets the target; a pull listing the same ones doubles it;
    one listing a new posting resets it."""
    f.make_source("cadence")
    one, two = _posting(1), _posting(2)
    _quiet_then_new(monkeypatch, [[one], [one], [one], [one, two]])

    seen = []
    for _ in range(4):
        task_id = f.make_task("ingest_source", {"source": "cadence"}, status="running")
        asyncio.run(ingest.handle_ingest_source(task_id, {"source": "cadence"}))
        seen.append(_interval("cadence"))

    assert seen == [3, 6, 12, 3]
    row = db.query_one("SELECT pull_requests FROM sources WHERE name = 'cadence'")
    assert row == {"pull_requests": 2}


# ---------------------------------------------------------------------------
# The scheduler


def test_the_scheduler_reads_the_computed_interval_and_the_cap(f):
    _source("quiet", interval=12)  # pulled 5 h ago: not due
    _source("capped", interval=12, cap=4)  # pulled 5 h ago: past its cap
    _source("changing", interval=3)  # pulled 4 h ago: due
    _source("fresh")  # never computed: the target, 3 h; pulled 2 h ago
    _source("hourly", cap=1)  # pulled 30 min ago, still due every cycle
    for name, hours in (("quiet", 5), ("capped", 5), ("changing", 4), ("fresh", 2)):
        _pulled(name, hours)
    _pulled("hourly", 0.5)

    worker.schedule_ingest_cycle()

    assert set(_queued()) == {"capped", "changing", "hourly"}


def test_failure_back_off_starts_from_the_computed_interval(f):
    _source("failing", interval=6)
    _pulled("failing", 8, status="failed")
    _pulled("failing", 7, status="failed")
    # Two failures in a row: twice the 6 h interval, so it waits until 12 h.
    assert queue.backing_off(["failing"]) == {"failing"}
    worker.schedule_ingest_cycle()
    assert "failing" not in _queued()


def test_the_budget_limits_a_cycle_and_counts_what_it_already_enqueued(f):
    write_config("ingest_interval_minutes", 60)
    write_config("ingest_requests_per_minute", 1)  # 60 a cycle
    for n in range(10):
        _source(f"wd{n}", requests=10)

    worker.schedule_ingest_cycle()
    queued = _queued()
    # Taken while the total is under 60: six pulls of ten.
    assert len(queued) == 6
    assert {payload["requests"] for payload in queued.values()} == {10}

    # The same cycle again: the budget is spent, nothing more is added.
    worker.schedule_ingest_cycle()
    assert len(_queued()) == 6


def test_an_unmeasured_source_is_estimated_by_its_format():
    assert (
        pull_cadence.estimate("https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/careers/jobs", None)
        == 28
    )
    assert pull_cadence.estimate("https://boards-api.greenhouse.io/v1/boards/a/jobs", None) == 1
    assert pull_cadence.estimate("https://other.test/jobs.json", None) == 2
    assert (
        pull_cadence.estimate("https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/careers/jobs", 7)
        == 7
    )


def _due(n: int, overdue: frozenset[int] = frozenset()) -> list[dict]:
    return [
        {
            "name": f"s{i:02}",
            "listings_url": f"https://s{i}.test/jobs.json",
            "pull_requests": 1,
            "overdue": i in overdue,
        }
        for i in range(n)
    ]


def test_overdue_sources_go_first():
    due = _due(20, overdue=frozenset({3, 11, 17}))
    for seed in ("2026-12-06T08:00", "2026-12-06T09:00", "2026-12-06T10:00"):
        taken = [source["name"] for source, _ in pull_cadence.take(due, 3, seed)]
        assert sorted(taken) == ["s03", "s11", "s17"]


def test_the_order_is_shuffled_each_cycle_and_fixed_by_the_seed():
    due = _due(20)

    def order(seed: str) -> list[str]:
        return [source["name"] for source, _ in pull_cadence.take(due, 100, seed)]

    assert order("2026-12-06T08:00") == order("2026-12-06T08:00")
    assert order("2026-12-06T08:00") != order("2026-12-06T09:00")
    # The input's order does not matter, only the seed: every worker
    # running the pass in one cycle takes the same pulls.
    assert [s["name"] for s, _ in pull_cadence.take(list(reversed(due)), 100, "c")] == [
        s["name"] for s, _ in pull_cadence.take(due, 100, "c")
    ]


def test_the_scheduler_puts_an_overdue_source_ahead_within_the_budget(f):
    write_config("ingest_interval_minutes", 60)
    write_config("ingest_requests_per_minute", 1)
    for n in range(8):
        _source(f"due{n}", interval=3, requests=30)
        _pulled(f"due{n}", 4)
    _source("starved", interval=3, requests=30)
    _pulled("starved", 13)  # past the 12 h ceiling

    worker.schedule_ingest_cycle()

    queued = _queued()
    assert "starved" in queued and len(queued) == 2


# ---------------------------------------------------------------------------
# The migration, and images from before it


def _migration():
    spec = importlib.util.spec_from_file_location("pull_cadence_migration", _MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(step: str) -> None:
    engine = sa.create_engine(
        os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://")
    )
    try:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            getattr(_migration(), step)()
    finally:
        engine.dispose()


def test_the_migration_keeps_explicit_intervals_as_caps_and_the_old_default_as_none(f):
    _run("downgrade")
    try:
        for name, hours in (("daily", 24), ("hourly", 1), ("four", 4), ("weekly", 168)):
            db.execute(
                "INSERT INTO sources (name, listings_url, ingest_interval_hours) "
                "VALUES (%s, %s, %s)",
                (name, f"https://{name}.test/jobs.json", hours),
            )
    finally:
        _run("upgrade")
    rows = {
        row["name"]: (row["pull_cap_hours"], row["ingest_interval_hours"])
        for row in db.query("SELECT name, pull_cap_hours, ingest_interval_hours FROM sources")
    }
    assert rows == {
        "daily": (None, 24),
        "hourly": (1, 1),
        "four": (4, 4),
        "weekly": (168, 168),
    }, "the column older images read is left as it was"


# The due query of the scheduler before the computed interval, verbatim: what
# an older image still running during the roll asks of the same rows.
_OLD_IMAGE_DUE = """
    SELECT name, listings_url FROM sources s WHERE active
      AND NOT EXISTS (
        SELECT 1 FROM tasks t WHERE t.kind = 'ingest_source' AND t.status = 'pending'
          AND t.payload->>'source' = s.name)
      AND (s.ingest_interval_hours <= 1 OR NOT EXISTS (
        SELECT 1 FROM tasks t WHERE t.kind = 'ingest_source'
          AND t.status IN ('running', 'done')
          AND t.payload->>'source' = s.name
          AND t.created_at > CASE WHEN s.ingest_interval_hours %% 24 = 0
            THEN %(anchor)s - make_interval(hours => s.ingest_interval_hours - 24)
            ELSE now() - make_interval(hours => s.ingest_interval_hours) END))
"""


def test_an_older_image_still_schedules_every_source_as_it_did(client, admin_headers, f):
    """Images from before the computed interval read only
    ingest_interval_hours, as a number. Every write keeps it one: the cap,
    or 24 for a source with none, which an older image pulls daily as before.
    """
    for name, cap in (("uncapped", None), ("hourly", 1)):
        r = client.post(
            "/v1/admin/sources",
            json={
                "name": name,
                "listings_url": f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs",
                "pull_cap_hours": cap,
            },
            headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        _pulled(name, 2)
    assert db.query_one("SELECT 1 FROM sources WHERE ingest_interval_hours IS NULL") is None

    write_config("daily_ingest_hour", (datetime.datetime.now(datetime.UTC).hour - 3) % 24)
    anchor = queue.daily_pull_anchor(datetime.datetime.now(datetime.UTC))
    due = {row["name"] for row in db.query(_OLD_IMAGE_DUE, {"anchor": anchor})}
    assert due == {"hourly"}, "the uncapped source was pulled since the daily hour"
