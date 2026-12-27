"""schedule_ingest_cycle: one queued ingest per source, however far behind."""

from __future__ import annotations

import datetime

from api import db, queue, time_zone, worker
from api.board import visibility
from api.task_priority import Priority
from api.worker_lifecycle import scheduling
from tests.config_support import write_config
from tests.factories.jobs import make_job
from tests.factories.sources import make_source, pull_every
from tests.factories.tasks import make_task
from tests.factories.users import make_user
from tests.factories.workers import make_worker


def test_a_bucket_is_as_wide_as_its_setting_at_any_width():
    """board_refresh_minutes takes any positive number. Counted within the
    hour, 90 minutes gave a bucket an hour, so every board was recomputed
    every 60."""

    def label(hour: int, minute: int, width: int) -> str:
        at = datetime.datetime(2026, 12, 1, hour, minute, 59, tzinfo=datetime.UTC)
        return scheduling._bucket_label(at, width)

    assert [label(h, m, 90) for h in range(3) for m in (0, 30)] == [
        *["2026-12-01T00:00"] * 3,
        *["2026-12-01T01:30"] * 3,
    ]
    # A divisor of 60 keeps the keys it had.
    assert label(5, 44, 15) == "2026-12-01T05:30"
    assert label(5, 44, 60) == "2026-12-01T05:00"
    assert label(5, 44, 1) == "2026-12-01T05:44"


def _pending(source: str) -> int:
    row = db.query_one(
        "SELECT count(*) AS n FROM tasks WHERE kind = 'ingest_source' AND status = 'pending' "
        "AND payload->>'source' = %s",
        (source,),
    )
    assert row is not None
    return row["n"]


def _anchor_hours_ago(hours: int) -> None:
    """Put daily_ingest_hour `hours` (to `hours` + 1) before now, so a test
    does not depend on the time of day the suite runs."""
    now = datetime.datetime.now(time_zone.zone())
    hour = (now - datetime.timedelta(hours=hours)).hour
    write_config("daily_ingest_hour", hour)


def _pulled(source: str, status: str, hours_ago: float) -> None:
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at, finished_at) "
        "VALUES ('ingest_source', %s, %s, now() - make_interval(secs => %s), "
        "CASE WHEN %s = 'running' THEN NULL ELSE now() - make_interval(secs => %s) END)",
        (db.jsonb({"source": source}), status, hours_ago * 3600, status, hours_ago * 3600),
    )


def test_a_source_still_queued_from_the_last_cycle_is_not_queued_again(monkeypatch):
    """The dedupe key is per cycle, so a queue that falls behind the hour used
    to grow by one task per source per hour. A pending ingest is the whole
    of what the next cycle would add; a running one is not, because its
    successor is claimed the moment it finishes."""
    make_worker()  # a live worker that claims pulls: the cycle's budget
    make_source("queued")
    make_source("in_flight")
    make_source("idle")
    make_source("off", active=False)
    for name in ("queued", "in_flight", "idle", "off"):
        pull_every(name, 1)
    make_task("ingest_source", {"source": "queued", "cycle": "old"}, status="pending")
    make_task("ingest_source", {"source": "in_flight", "cycle": "old"}, status="running")

    worker.schedule_ingest_cycle()

    assert _pending("queued") == 1
    assert _pending("in_flight") == 1
    assert _pending("idle") == 1
    assert _pending("off") == 0

    # The same cycle again adds nothing: the per-cycle dedupe still holds.
    worker.schedule_ingest_cycle()
    assert _pending("idle") == 1


def test_a_daily_source_is_pulled_once_a_day_and_a_failure_counts_too():
    """A source on a longer interval than the cycle waits while its last
    successful or in-flight pull is younger than the interval. A failed pull
    counts as well: retried every cycle, a board answering 404 was pulled 24
    times a day (tests/test_ingest_backoff.py has the run that backs off)."""
    make_worker()  # a live worker that claims pulls: the cycle's budget
    for name in ("done_recently", "done_long_ago", "failed_recently", "running_now"):
        make_source(name)
        pull_every(name, 24)
    _anchor_hours_ago(5)
    db.execute(
        """
        INSERT INTO tasks (kind, payload, status, created_at, finished_at) VALUES
          ('ingest_source', %s, 'done', now() - interval '2 hours', now() - interval '2 hours'),
          ('ingest_source', %s, 'done', now() - interval '30 hours', now() - interval '30 hours'),
          ('ingest_source', %s, 'failed', now() - interval '2 hours', now() - interval '2 hours'),
          ('ingest_source', %s, 'running', now() - interval '10 minutes', NULL)
        """,
        (
            db.jsonb({"source": "done_recently"}),
            db.jsonb({"source": "done_long_ago"}),
            db.jsonb({"source": "failed_recently"}),
            db.jsonb({"source": "running_now"}),
        ),
    )

    worker.schedule_ingest_cycle()

    assert _pending("done_recently") == 0
    assert _pending("running_now") == 0
    assert _pending("done_long_ago") == 1
    assert _pending("failed_recently") == 0


def test_a_daily_source_is_pulled_at_the_configured_hour_not_a_day_after_its_last_pull():
    """An age check alone kept every daily board at the hour its first pull
    landed: 7,740 of their pulls in two days were queued in the 8 pm Eastern
    hour, so batched verdicts arrived the next morning. A board pulled before
    today's hour is due at that hour even though less than a day has passed;
    one pulled since is not. Whole-day intervals count back from the hour;
    other intervals keep the age check."""
    make_worker()  # a live worker that claims pulls: the cycle's budget
    _anchor_hours_ago(5)
    for name, interval, status, hours_ago in (
        ("daily_before_hour", 24, "done", 7),
        ("daily_since_hour", 24, "done", 3),
        ("weekly_recent", 168, "done", 72),
        ("weekly_stale", 168, "done", 8 * 24),
        ("four_hourly_recent", 4, "done", 3),
        ("four_hourly_stale", 4, "done", 5),
    ):
        make_source(name)
        pull_every(name, interval)
        _pulled(name, status, hours_ago)

    worker.schedule_ingest_cycle()

    assert _pending("daily_before_hour") == 1
    assert _pending("daily_since_hour") == 0
    assert _pending("weekly_recent") == 0
    assert _pending("weekly_stale") == 1
    assert _pending("four_hourly_recent") == 0
    assert _pending("four_hourly_stale") == 1


def test_the_daily_anchor_keeps_its_wall_clock_hour_across_dst():
    """5 pm in New York is 21:00 UTC in October and 22:00 UTC in November.
    The anchor before the hour is yesterday's, at yesterday's offset."""
    write_config("time_zone", "America/New_York")
    write_config("daily_ingest_hour", 17)
    utc = datetime.UTC

    def anchor(*when: int) -> datetime.datetime:
        return queue.daily_pull_anchor(datetime.datetime(*when, tzinfo=utc)).astimezone(utc)

    # DST ends 2026-11-01 02:00 Eastern.
    assert anchor(2026, 10, 14, 21, 30) == datetime.datetime(2026, 10, 14, 21, tzinfo=utc)
    assert anchor(2026, 10, 14, 20, 59) == datetime.datetime(2026, 10, 13, 21, tzinfo=utc)
    assert anchor(2026, 11, 1, 15, 0) == datetime.datetime(2026, 10, 31, 21, tzinfo=utc)
    assert anchor(2026, 11, 2, 12, 0) == datetime.datetime(2026, 11, 1, 22, tzinfo=utc)


def test_the_daily_anchor_follows_the_instance_time_zone():
    """UTC by default; another zone moves the same hour to its own wall
    clock, and Berlin's DST ends a week before New York's."""
    write_config("daily_ingest_hour", 17)
    utc = datetime.UTC

    def anchor(*when: int) -> datetime.datetime:
        return queue.daily_pull_anchor(datetime.datetime(*when, tzinfo=utc)).astimezone(utc)

    assert anchor(2026, 10, 14, 21, 30) == datetime.datetime(2026, 10, 14, 17, tzinfo=utc)
    write_config("time_zone", "Europe/Berlin")
    assert anchor(2026, 10, 14, 21, 30) == datetime.datetime(2026, 10, 14, 15, tzinfo=utc)
    assert anchor(2026, 10, 26, 21, 30) == datetime.datetime(2026, 10, 26, 16, tzinfo=utc)


def test_requirements_extraction_runs_only_when_switched_on():
    """Its one consumer is the market table and the deployed arm measured
    poorly, so the sweep is off until someone turns it on in config."""
    worker.schedule_ingest_cycle()
    kinds = {r["kind"] for r in db.query("SELECT DISTINCT kind FROM tasks")}
    assert "extract_comp" in kinds and "extract_requirements" not in kinds
    write_config("requirements_extraction_enabled", True)
    worker.schedule_ingest_cycle()
    assert db.query_one("SELECT 1 FROM tasks WHERE kind = 'extract_requirements'")


def test_mail_matching_is_scheduled_only_after_a_change():
    def queued() -> int:
        row = db.query_one(
            "SELECT count(*) AS n FROM tasks WHERE kind = 'match_mail' AND status = 'pending'"
        )
        assert row is not None
        return row["n"]

    # Never swept: the first sweep runs.
    worker.schedule_ingest_cycle()
    assert queued() == 1
    # The dedupe key is the cycle's; cleared so only the change check decides.
    db.execute(
        "UPDATE tasks SET status = 'done', started_at = now(), dedupe_key = NULL "
        "WHERE kind = 'match_mail'"
    )
    worker.schedule_ingest_cycle()
    assert queued() == 0, "nothing changed since the last sweep"

    uid = make_user()
    db.execute(
        "INSERT INTO applications (user_id, company_name, source_provenance) "
        "VALUES (%s, 'Acme', 'tracker')",
        (uid,),
    )
    worker.schedule_ingest_cycle()
    assert queued() == 1


def test_mail_classification_is_not_scheduled_when_switched_off():
    write_config("mail_classification_enabled", False)
    worker.schedule_ingest_cycle()
    assert not db.query_one("SELECT 1 FROM tasks WHERE kind = 'classify_mail'")


def test_a_board_is_recomputed_only_for_someone_who_can_have_one():
    """The cycle queued a recompute for every users row. One row that had
    signed in once, with no subscription, no board row and no upload, drew
    825 full recomputes in a day for zero rows, 60 percent of the real
    person's. A person is worth a recompute when the predicate can admit
    anything for them: a subscription, an acted-on row, or an upload."""
    subscribed = make_user(sub="subscribed")
    uploader = make_user(sub="uploader")
    bare = make_user(sub="bare")
    make_source("s1")
    db.execute("INSERT INTO user_sources (user_id, source) VALUES (%s, %s)", (subscribed, "s1"))
    make_job(uploaded_by=uploader)
    worker.schedule_ingest_cycle()
    queued = {
        int(r["uid"])
        for r in db.query(
            "SELECT payload->>'user_id' AS uid FROM tasks WHERE kind = 'recompute_board'"
        )
    }
    assert subscribed in queued and uploader in queued and bare not in queued


def test_a_person_with_a_recompute_still_queued_gets_no_second_one():
    """The dedupe key is per board_refresh_minutes bucket, so a queue that
    fell behind grew by one recompute per person per bucket: 66 were pending
    for three people on 2026-10-10. A running one does not block, because it
    may have read the board before what changed."""
    make_source("s1")
    queued = make_user(sub="queued")
    running = make_user(sub="running")
    for uid in (queued, running):
        db.execute("INSERT INTO user_sources (user_id, source) VALUES (%s, %s)", (uid, "s1"))
    make_task("recompute_board", {"user_id": queued, "cycle": "old"}, status="pending")
    make_task("recompute_board", {"user_id": running, "cycle": "old"}, status="running")

    worker.schedule_ingest_cycle()
    visibility.request_refresh(queued)

    pending = db.query(
        "SELECT payload->>'user_id' AS uid FROM tasks "
        "WHERE kind = 'recompute_board' AND status = 'pending'"
    )
    assert sorted(int(r["uid"]) for r in pending) == sorted([queued, running])


def test_a_person_waits_on_the_recompute_already_queued_for_them():
    """A preference edit finds the schedule's recompute still queued and
    gets no second one, so that one is raised to the person's priority."""
    uid = make_user(sub="edits")
    scheduled = make_task("recompute_board", {"user_id": uid, "cycle": "old"}, status="pending")

    visibility.request_refresh(uid)

    rows = db.query("SELECT id, priority FROM tasks WHERE kind = 'recompute_board'")
    assert [(r["id"], r["priority"]) for r in rows] == [(scheduled, Priority.INTERACTIVE)]
