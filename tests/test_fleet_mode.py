"""Fleet mode: an instance runs a fleet once two workers have run side by
side in the last week (each worker's heartbeat stamps peer_seen_at), or when fleet_mode says so. Outside it the settings
that only matter for several workers leave the config page and the fleet
detectors report nothing."""

from __future__ import annotations

import datetime

from api import db, fleet, worker
from api.config import CONFIG_KEYS
from api.config_keys.fleet import WORKER_MEMORY_RESERVE_MB
from api.health import alerts, detectors
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config

FLEET_KEYS = {
    "worker_task_slots",
    "worker_task_weights",
    "worker_memory_reserve_mb",
    "fleet_roll_minutes",
    "ingest_other_address_days",
    "queue_stall_minutes",
}


def _peer(name: str, started: str, seen: str) -> None:
    db.execute(
        "INSERT INTO worker_status (name, started_at, last_seen) "
        f"VALUES (%s, now() - interval '{started}', now() - interval '{seen}')",
        (name,),
    )


def _beat(monkeypatch, started_ago: datetime.timedelta) -> None:
    """This process's heartbeat, as api.worker sends it, from a run that
    started `started_ago`. The first report inserts the row; the stamp is
    judged on the ones after it."""
    started = datetime.datetime.now(datetime.UTC) - started_ago
    monkeypatch.setattr(worker, "_PROCESS_STARTED_AT", started)
    worker._report_worker_status()
    worker._report_worker_status()


def _fleet_stamped(name: str) -> None:
    db.execute(
        "INSERT INTO worker_status (name, last_seen, peer_seen_at) VALUES (%s, now(), now())",
        (name,),
    )


def test_one_worker_is_not_a_fleet(monkeypatch):
    _beat(monkeypatch, datetime.timedelta(days=3))
    assert fleet.derived() is False


def test_a_worker_running_beside_another_stamps_the_fleet(monkeypatch):
    _peer("other", "3 days", "10 seconds")
    _beat(monkeypatch, datetime.timedelta(hours=1))
    assert fleet.derived() is True


def test_a_worker_replaced_under_a_new_name_is_not_a_fleet(monkeypatch):
    """A container named by its hostname comes back under a new name; the old
    row stopped beating before the new one started."""
    _peer("container-old", "3 days", "1 hour")
    _beat(monkeypatch, datetime.timedelta(minutes=59))
    assert fleet.derived() is False


def test_a_restart_while_the_other_host_is_down_keeps_the_fleet(monkeypatch):
    """Restarting overwrites started_at, and a roll restarts every worker; the
    stamp is what remembers that two ran together."""
    _peer("other", "3 days", "10 seconds")
    _beat(monkeypatch, datetime.timedelta(hours=1))
    db.execute("UPDATE worker_status SET last_seen = now() - interval '1 day' WHERE name = 'other'")
    _beat(monkeypatch, datetime.timedelta(seconds=1))
    assert fleet.derived() is True


def test_a_fleet_that_ended_more_than_a_week_ago_is_not_one_now():
    db.execute(
        "INSERT INTO worker_status (name, last_seen, peer_seen_at) "
        "VALUES ('a', now(), now() - interval '8 days')"
    )
    assert fleet.derived() is False


def test_the_setting_overrides_the_derived_fact():
    assert fleet.active() is False
    write_config("fleet_mode", "on")
    assert fleet.active() is True
    _fleet_stamped("a")
    write_config("fleet_mode", "off")
    assert fleet.active() is False
    write_config("fleet_mode", "auto")
    assert fleet.active() is True


def test_the_fleet_keys_are_the_ones_marked():
    assert {key for key, spec in CONFIG_KEYS.items() if spec.fleet} == FLEET_KEYS
    assert not CONFIG_KEYS["fleet_mode"].fleet


def test_the_config_page_leaves_fleet_keys_out_until_fleet_mode(client, admin_headers):
    body = client.get("/v1/admin/config", headers=admin_headers).json()
    assert body["fleet_mode"] is False
    assert not FLEET_KEYS & set(body["keys"]) and not FLEET_KEYS & set(body["config"])
    assert body["keys"]["fleet_mode"]["choices"] == ["auto", "on", "off"]

    write_config("fleet_mode", "on")
    body = client.get("/v1/admin/config", headers=admin_headers).json()
    assert body["fleet_mode"] is True
    assert set(body["keys"]) == set(CONFIG_KEYS)
    assert body["keys"]["worker_task_slots"]["fleet"] is True


def test_a_hidden_key_is_refused_and_a_shown_one_is_written(client, admin_headers):
    refused = client.put(
        "/v1/admin/config/worker_memory_reserve_mb", headers=admin_headers, json={"value": 256}
    )
    assert refused.status_code == 409, refused.text
    assert WORKER_MEMORY_RESERVE_MB.read() == 512

    write_config("fleet_mode", "on")
    written = client.put(
        "/v1/admin/config/worker_memory_reserve_mb", headers=admin_headers, json={"value": 256}
    )
    assert written.status_code == 200, written.text
    assert WORKER_MEMORY_RESERVE_MB.read() == 256


def test_the_fleet_pages_report_fleet_mode(client, admin_headers):
    for path, read in (
        ("/v1/admin/workers", lambda b: b["fleet_mode"]),
        ("/v1/admin/queue", lambda b: b["fleet_mode"]),
        ("/v1/admin/overview", lambda b: b["fleet"]["fleet_mode"]),
    ):
        assert read(client.get(path, headers=admin_headers).json()) is False, path
    _fleet_stamped("a")
    for path, read in (
        ("/v1/admin/workers", lambda b: b["fleet_mode"]),
        ("/v1/admin/queue", lambda b: b["fleet_mode"]),
        ("/v1/admin/overview", lambda b: b["fleet"]["fleet_mode"]),
    ):
        assert read(client.get(path, headers=admin_headers).json()) is True, path


def _stalled_worker() -> None:
    db.execute(
        "INSERT INTO worker_status (name, last_seen, current_task_id) VALUES ('idle', now(), NULL)"
    )
    db.execute(
        "INSERT INTO tasks (kind, payload, status, created_at) "
        "VALUES ('classify_mail', '{}', 'pending', now() - interval '1 hour')"
    )


def test_fleet_detectors_run_only_in_fleet_mode():
    _stalled_worker()
    assert not [f for f in detectors.detect() if f["kind"] == "queue_stalled"]
    write_config("fleet_mode", "on")
    assert [f["subject"] for f in detectors.detect() if f["kind"] == "queue_stalled"] == ["idle"]


def test_leaving_fleet_mode_resolves_the_fleet_alerts():
    """Outside fleet mode the section runs and finds nothing, so what it
    opened resolves after the grace period instead of staying open
    unobserved."""
    db.execute(
        "INSERT INTO health_alerts (kind, subject, severity, message, last_seen) "
        "VALUES ('queue_stalled', 'gone', 'critical', 'm', now() - interval '1 day')"
    )
    alerts.record(detectors.detect())
    row = db.query_one("SELECT resolved_at FROM health_alerts WHERE kind = 'queue_stalled'")
    assert row is not None and row["resolved_at"] is not None
