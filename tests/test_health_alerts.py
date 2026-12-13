"""api.health_alerts, the one writer of health_alerts: an alert opens once per
kind and subject, a refresh restates it or keeps its first words as its
writer asks, and each opening and resolution is one telemetry event."""

from typing import Any

import pytest

from api import db, health_alerts, telemetry


@pytest.fixture
def events(monkeypatch) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        telemetry, "capture", lambda event, properties=None, **_: seen.append((event, properties))
    )
    return seen


def _open_row(kind: str, subject: str) -> dict[str, Any]:
    row = db.query_one(
        "SELECT id, severity, message, detail FROM health_alerts "
        "WHERE kind = %s AND subject = %s AND resolved_at IS NULL",
        (kind, subject),
    )
    assert row is not None
    return row


def test_an_alert_opens_once_and_a_refresh_restates_it(events):
    opened = health_alerts.open_or_refresh("k", "s", "warning", "first", {"n": 1})
    assert opened is not None
    assert health_alerts.open_or_refresh("k", "s", "critical", "second", {"n": 2}) is None
    row = _open_row("k", "s")
    assert (row["id"], row["severity"], row["message"], row["detail"]) == (
        opened,
        "critical",
        "second",
        {"n": 2},
    )
    assert events == [
        (
            "alert_opened",
            {"kind": "k", "subject": "s", "severity": "warning", "alert_id": opened},
        )
    ]


def test_a_refresh_without_restating_keeps_the_first_words(events):
    health_alerts.open_or_refresh("k", "s", "critical", "first", {"n": 1}, restate=False)
    assert (
        health_alerts.open_or_refresh("k", "s", "warning", "second", {"n": 2}, restate=False)
        is None
    )
    row = _open_row("k", "s")
    assert (row["severity"], row["message"], row["detail"]) == ("critical", "first", {"n": 1})


def test_resolving_closes_the_alert_and_a_new_one_can_open(events):
    first = health_alerts.open_or_refresh("k", "s", "warning", "m", {})
    other = health_alerts.open_or_refresh("k", "t", "warning", "m", {})
    assert health_alerts.resolve_open("k", "s") == [first]
    assert health_alerts.resolve_open("k", "s") == []
    health_alerts.resolve([other])
    assert db.query("SELECT id FROM health_alerts WHERE resolved_at IS NULL") == []
    assert [e for e in events if e[0] == "alert_resolved"] == [
        ("alert_resolved", {"kind": "k", "subject": "s", "alert_id": first}),
        ("alert_resolved", {"kind": "k", "subject": "t", "alert_id": other}),
    ]
    assert health_alerts.open_or_refresh("k", "s", "warning", "m", {}) not in (None, first)


def test_marking_notified_keeps_the_first_stamp():
    alert = health_alerts.open_or_refresh("k", "s", "warning", "m", {})
    assert alert is not None
    health_alerts.mark_notified([alert])
    stamped = db.query_one("SELECT notified_at FROM health_alerts WHERE id = %s", (alert,))
    health_alerts.mark_notified([alert])
    assert db.query_one("SELECT notified_at FROM health_alerts WHERE id = %s", (alert,)) == stamped
