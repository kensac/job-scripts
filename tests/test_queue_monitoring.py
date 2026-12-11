"""The queue as something a person can see: two detectors for it not moving,
the admin summaries of it and of what ingest delivered, and the per-kind
gauges. Each detector has the case that must fire and the one that must not."""

from __future__ import annotations

from api import db, metrics
from api.config_keys.health import INGEST_BACKLOG_CYCLES
from api.health.fleet import _detect_fleet
from api.health.queue import _detect_queue
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.jobs import make_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task


def _worker(name: str, *, idle: bool, seen_minutes_ago: float = 0.5) -> None:
    db.execute(
        "INSERT INTO worker_status (name, current_task_id, last_seen) "
        "VALUES (%s, %s, now() - make_interval(secs => %s)) "
        "ON CONFLICT (name) DO UPDATE SET current_task_id = EXCLUDED.current_task_id, "
        "last_seen = EXCLUDED.last_seen",
        (name, None if idle else 1, seen_minutes_ago * 60),
    )


def _pending(kind: str, minutes_ago: float, payload: dict | None = None) -> None:
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) "
        "VALUES (%s, %s, 'pending', now() - make_interval(mins => %s))",
        (kind, db.jsonb(payload or {}), minutes_ago),
    )


def _queue_alerts():
    return {(a["kind"], a["subject"]) for a in _detect_queue()}


def _stalls():
    return {(a["kind"], a["subject"]) for a in _detect_fleet() if a["kind"] == "queue_stalled"}


def test_an_idle_worker_beside_old_pending_work_is_a_stall_and_a_busy_one_is_not(set_config):
    set_config("fleet_mode", "on")
    _worker("idle-fresh", idle=True)
    _worker("busy", idle=False)
    # Gone, not idle: the reaper's problem, not this detector's.
    _worker("idle-stale", idle=True, seen_minutes_ago=30)
    assert _stalls() == set()
    _pending("classify_mail", 3)
    # Three minutes is one poll's worth of latency, not a stall.
    assert _stalls() == set()
    _pending("classify_mail", 15)
    assert _stalls() == {("queue_stalled", "idle-fresh")}
    # The threshold is persisted config, not a constant.
    db.execute("UPDATE app_config SET value = '30' WHERE key = 'queue_stall_minutes'")
    assert _stalls() == set()


def test_the_fleet_and_queue_views_agree_on_which_workers_are_alive(client, admin_headers):
    # Between the 90 seconds the fleet view once used and the queue's two
    # minutes, where the two pages disagreed; and past both.
    _worker("late-beat", idle=False, seen_minutes_ago=1.75)
    _worker("gone", idle=True, seen_minutes_ago=3)

    fleet = client.get("/v1/admin/workers", headers=admin_headers).json()["rows"]
    queue = client.get("/v1/admin/queue", headers=admin_headers).json()["workers"]

    expected = {("late-beat", True), ("gone", False)}
    assert {(w["name"], w["alive"]) for w in fleet} == expected
    assert {(w["name"], w["fresh"]) for w in queue} == expected


def test_the_fleet_view_counts_each_workers_last_day_and_an_idle_one_as_zero(client, admin_headers):
    _worker("worked", idle=True)
    _worker("idle", idle=True)
    for status, hours_ago in (("done", 1), ("done", 2), ("failed", 3), ("done", 30)):
        db.execute(
            "INSERT INTO tasks (kind, payload, status, worker, finished_at) "
            "VALUES ('verify_new', '{}', %s, 'worked', now() - make_interval(hours => %s))",
            (status, hours_ago),
        )

    fleet = client.get("/v1/admin/workers", headers=admin_headers).json()["rows"]

    # The 30-hour-old task is outside the day; a worker with nothing in it
    # reads 0, not null.
    assert {(w["name"], w["done_24h"], w["failed_24h"]) for w in fleet} == {
        ("worked", 2, 1),
        ("idle", 0, 0),
    }


def test_ingest_pending_past_two_cycles_is_a_backlog_and_within_one_is_not(set_config, monkeypatch):

    set_config("ingest_interval_minutes", 60)
    _pending("ingest_source", 90, {"source": "a"})
    assert _queue_alerts() == set()
    _pending("ingest_source", 150, {"source": "b"})
    alerts = _detect_queue()
    assert [(a["kind"], a["subject"]) for a in alerts] == [("ingest_backlog", "ingest_source")]
    assert alerts[0]["detail"]["pending"] == 2 and alerts[0]["detail"]["limit_minutes"] == 120
    db.execute("UPDATE app_config SET value = '3' WHERE key = 'ingest_backlog_cycles'")
    assert _queue_alerts() == set()


def test_the_queue_summary_says_what_waits_who_works_and_how_fast(client, admin_headers):
    make_source("acme")
    _pending("ingest_source", 40, {"source": "acme"})
    _pending("ingest_source", 5, {"source": "acme"})
    _pending("verify_new", 1)
    running = make_task("ingest_source", {"source": "acme"}, status="running")
    db.execute("UPDATE tasks SET worker = 'host-a', started_at = now() WHERE id = %s", (running,))
    for status, secs in (("done", 30), ("done", 90), ("failed", 10)):
        tid = make_task("ingest_source", {"source": "acme"}, status=status)
        db.execute(
            "UPDATE tasks SET worker = 'host-b', started_at = now() - make_interval(secs => %s), "
            "finished_at = now() WHERE id = %s",
            (secs, tid),
        )
    _worker("host-a", idle=False)
    _worker("host-b", idle=True)

    body = client.get("/v1/admin/queue", params={"hours": 2}, headers=admin_headers).json()
    assert body["hours"] == 2
    assert {(r["kind"], r["pending"]) for r in body["pending"]} == {
        ("ingest_source", 2),
        ("verify_new", 1),
    }
    ingest = next(r for r in body["pending"] if r["kind"] == "ingest_source")
    assert ingest["oldest_minutes"] == 40
    assert [(r["kind"], r["worker"], r["source"]) for r in body["in_flight"]] == [
        ("ingest_source", "host-a", "acme")
    ]
    (t,) = body["throughput"]
    assert (t["worker"], t["kind"], t["done"], t["failed"]) == ("host-b", "ingest_source", 2, 1)
    assert 40 <= t["avg_seconds"] <= 46
    assert {(w["name"], w["fresh"]) for w in body["workers"]} == {
        ("host-a", True),
        ("host-b", True),
    }
    # The window is bounded, not trusted.
    assert (
        client.get("/v1/admin/queue", params={"hours": 99999}, headers=admin_headers).json()[
            "hours"
        ]
        == 24 * 7
    )


def test_the_ingest_summary_reads_the_counts_each_pull_left_behind(client, admin_headers):
    make_source("board")
    make_source("mirror")
    db.execute("INSERT INTO source_groups (name, members) VALUES ('b', ARRAY['board'])")
    for name, progress in (
        ("board", {"fetched": 400, "kept": 40, "cached": 12, "fetch_failed": 3, "gone": 1}),
        ("board", {"fetched": 410, "kept": 42, "cached": 2, "fetch_failed": 0, "gone": 0}),
        ("mirror", {"fetched": 2900, "kept": 2900, "cached": 0, "fetch_failed": 0, "gone": 0}),
    ):
        tid = make_task("ingest_source", {"source": name}, status="done")
        db.execute(
            "UPDATE tasks SET finished_at = now(), progress = %s WHERE id = %s",
            (db.jsonb({"done": 0, "total": 0, "label": name, **progress}), tid),
        )
    # A failed pull counts as a pull and leaves no counts.
    tid = make_task("ingest_source", {"source": "board"}, status="failed")
    db.execute("UPDATE tasks SET finished_at = now() WHERE id = %s", (tid,))
    make_job(source="board", url="https://board.test/1")
    make_job(source="board", url="https://board.test/2")

    body = client.get("/v1/admin/ingest", params={"hours": 24}, headers=admin_headers).json()
    rows = {r["name"]: r for r in body["rows"]}
    assert rows["board"]["groups"] == ["b"]
    # No cap of its own: served as pulled at least every ingest_ceiling_hours.
    assert (rows["board"]["pull_cap_hours"], rows["board"]["ingest_interval_hours"]) == (None, 12)
    assert (rows["board"]["pulls"], rows["board"]["failed_pulls"]) == (3, 1)
    assert (rows["board"]["fetched"], rows["board"]["kept"], rows["board"]["cached"]) == (
        810,
        82,
        14,
    )
    assert (rows["board"]["fetch_failed"], rows["board"]["gone"], rows["board"]["new_jobs"]) == (
        3,
        1,
        2,
    )
    # Mirror: pulled and fetched plenty, produced nothing new. Visible as such.
    assert (rows["mirror"]["fetched"], rows["mirror"]["new_jobs"]) == (2900, 0)
    assert body["totals"]["fetched"] == 3710 and body["totals"]["new_jobs"] == 2
    # Ordered by what was actually new.
    assert body["rows"][0]["name"] == "board"


def test_queue_gauges_read_zero_for_a_kind_that_drained():
    _pending("classify_mail", 10)
    metrics.refresh_queue_gauges()
    assert metrics.TASK_QUEUE_BY_KIND.labels("classify_mail", "pending")._value.get() == 1
    assert metrics.OLDEST_PENDING_AGE_BY_KIND.labels("classify_mail")._value.get() >= 600
    db.execute("UPDATE tasks SET status = 'done' WHERE kind = 'classify_mail'")
    metrics.refresh_queue_gauges()
    assert metrics.TASK_QUEUE_BY_KIND.labels("classify_mail", "pending")._value.get() == 0
    assert metrics.OLDEST_PENDING_AGE_BY_KIND.labels("classify_mail")._value.get() == 0


def test_the_two_thresholds_are_admin_config(client, admin_headers, set_config):
    # queue_stall_minutes judges one worker against the others: a fleet key.
    set_config("fleet_mode", "on")
    cfg = client.get("/v1/admin/config", headers=admin_headers).json()["config"]
    assert (cfg["queue_stall_minutes"], cfg["ingest_backlog_cycles"]) == (10, 2)
    r = client.put(
        "/v1/admin/config/ingest_backlog_cycles", json={"value": 3}, headers=admin_headers
    )
    assert r.status_code == 200 and INGEST_BACKLOG_CYCLES.read() == 3
    r = client.put("/v1/admin/config/queue_stall_minutes", json={"value": 0}, headers=admin_headers)
    assert r.status_code == 400


def test_a_worker_that_stopped_can_be_forgotten_and_a_live_one_cannot(client, admin_headers):
    _worker("test-gone", idle=True, seen_minutes_ago=60 * 24 * 40)
    _worker("test-live", idle=True)
    gone = client.delete("/v1/admin/workers/test-gone", headers=admin_headers)
    assert gone.status_code == 200 and gone.json()["forgotten"] == "test-gone"
    live = client.delete("/v1/admin/workers/test-live", headers=admin_headers)
    assert live.status_code == 409 and live.json()["detail"]["code"] == "WORKER_ALIVE"
    assert client.delete("/v1/admin/workers/test-gone", headers=admin_headers).status_code == 404
    names = {
        w["name"] for w in client.get("/v1/admin/workers", headers=admin_headers).json()["rows"]
    }
    assert "test-gone" not in names and "test-live" in names
