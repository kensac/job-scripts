"""The admin home's one read: what waits on a person, the fleet, each task
kind's backlog and last day, provider batches, and spend against the weekly
ceiling. Each count has the row that must be in it and the one that must not."""

from __future__ import annotations

from api import db
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job
from tests.factories.users import make_user


def _overview(client, admin_headers) -> dict:
    response = client.get("/v1/admin/overview", headers=admin_headers)
    assert response.status_code == 200
    return response.json()


def _finished(kind: str, status: str, hours_ago: float) -> None:
    db.execute(
        "INSERT INTO tasks (kind, payload, status, finished_at) "
        "VALUES (%s, '{}', %s, now() - make_interval(secs => %s))",
        (kind, status, hours_ago * 3600),
    )


def test_the_overview_is_admin_only(client, user_headers):
    assert client.get("/v1/admin/overview", headers=user_headers).status_code == 403


def test_open_alerts_count_by_severity_and_resolved_ones_do_not(client, admin_headers):
    db.execute(
        "INSERT INTO health_alerts (kind, subject, severity, message, resolved_at) VALUES "
        "('a', 'x', 'critical', 'm', NULL), ('b', 'y', 'warning', 'm', NULL), "
        "('c', 'z', 'warning', 'm', NULL), ('d', 'w', 'critical', 'm', now())"
    )

    attention = _overview(client, admin_headers)["attention"]

    assert (attention["alerts_critical"], attention["alerts_warning"]) == (1, 2)


def test_inbox_counts_only_open_items(client, admin_headers):
    uid = make_user()
    job_id = make_job()
    db.execute(
        "INSERT INTO reports (user_id, job_id, kind, status) VALUES "
        "(%s, %s, 'other', 'open'), (%s, %s, 'other', 'resolved')",
        (uid, job_id, uid, job_id),
    )
    db.execute(
        "INSERT INTO source_requests (user_id, url, status) VALUES "
        "(%s, 'https://a.example', 'open'), (%s, 'https://b.example', 'dismissed')",
        (uid, uid),
    )

    attention = _overview(client, admin_headers)["attention"]

    assert attention["reports_open"] == 1
    assert attention["source_requests_open"] == 1
    assert attention["list_feedback_open"] == 0


def test_the_fleet_counts_live_and_busy_workers_and_their_releases(client, admin_headers):
    db.execute(
        "INSERT INTO worker_status (name, current_task_ids, release, last_seen) VALUES "
        "('busy', '{7}', 'r2', now()), ('idle', '{}', 'r1', now()), "
        "('gone', '{8}', 'r0', now() - interval '1 hour')"
    )

    fleet = _overview(client, admin_headers)["fleet"]

    # The stopped worker is counted but neither alive nor busy, and its
    # release is not the fleet's.
    assert fleet == {
        "workers": 3,
        "alive": 2,
        "busy": 1,
        "releases": ["r1", "r2"],
        "fleet_mode": False,
    }


def test_each_kind_shows_its_backlog_beside_its_last_day(client, admin_headers):
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) VALUES "
        "('verify_new', '{}', 'pending', now() - interval '40 minutes'), "
        "('verify_new', '{}', 'pending', now() - interval '5 minutes'), "
        "('verify_new', '{}', 'running', now())"
    )
    _finished("ingest_source", "done", 1)
    _finished("ingest_source", "failed", 2)
    # Outside the day: in neither count.
    _finished("ingest_source", "failed", 30)
    _finished("poll_batches", "done", 3)

    body = _overview(client, admin_headers)
    kinds = {k["kind"]: k for k in body["kinds"]}

    assert body["recent_hours"] == 24
    assert set(kinds) == {"verify_new", "ingest_source", "poll_batches"}
    # Failing kinds lead, then the deepest backlog.
    assert [k["kind"] for k in body["kinds"]][:2] == ["ingest_source", "verify_new"]
    verify = kinds["verify_new"]
    assert (verify["pending"], verify["in_flight"], verify["done_recent"]) == (2, 1, 0)
    assert verify["oldest_pending_minutes"] == 40
    ingest = kinds["ingest_source"]
    assert (ingest["done_recent"], ingest["failed_recent"], ingest["pending"]) == (1, 1, 0)
    assert ingest["last_failed_at"] is not None
    assert ingest["oldest_pending_minutes"] is None


def test_batches_split_in_flight_from_the_days_terminal_ones(client, admin_headers):
    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, purpose, model, requests, status, "
        "submitted_at, updated_at, completed_at) VALUES "
        "('b1', 'filters', 'm', 40, 'in_progress', now() - interval '3 hours', now(), NULL), "
        "('b2', 'filters', 'm', 10, 'validating', now() - interval '1 hour', now(), NULL), "
        "('b3', 'filters', 'm', 5, 'completed', now() - interval '5 hours', now(), now()), "
        "('b4', 'filters', 'm', 5, 'expired', now() - interval '26 hours', now(), NULL), "
        "('b5', 'filters', 'm', 5, 'failed', now() - interval '50 hours', "
        " now() - interval '48 hours', now() - interval '48 hours')"
    )

    batches = _overview(client, admin_headers)["batches"]

    assert (batches["in_flight"], batches["in_flight_requests"]) == (2, 50)
    assert batches["oldest_in_flight_at"] is not None
    # The failure two days ago is outside the window.
    assert (batches["completed_recent"], batches["expired_recent"], batches["failed_recent"]) == (
        1,
        1,
        0,
    )


def test_spend_carries_the_two_week_trend_and_the_weekly_ceiling(client, admin_headers):
    db.execute(
        "INSERT INTO model_calls (payer, key_source, batched, purpose, model, prompt_tokens, "
        "completion_tokens, total_tokens, cached_tokens, cost_usd, created_at) VALUES "
        "('fleet', 'server', true, 'filters', 'm', 1, 1, 2, 0, 1.25, now()), "
        "('fleet', 'server', true, 'filters', 'm', 1, 1, 2, 0, NULL, now()), "
        "('fleet', 'server', true, 'filters', 'm', 1, 1, 2, 0, 9, now() - interval '20 days')"
    )

    spend = _overview(client, admin_headers)["spend"]

    assert spend["days"] == 14
    assert spend["totals"]["cost_usd"] == 1.25
    # An unpriced call is counted, never priced at zero.
    assert spend["totals"]["unpriced_calls"] == 1
    assert sum(d["cost_usd"] for d in spend["by_day"]) == 1.25
    cap = spend["spend_cap"]
    assert {"spent_usd", "cap_usd", "headroom_usd", "scope", "excludes"} <= cap.keys()
