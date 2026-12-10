"""Whether an alert was delivered must outlive the container that sent it.

An alert is mailed once, when it opens; nothing retries and nothing
reconciles. The only evidence used to be a log line inside a worker
container, and containers are replaced on every roll - eleven on 2026-09-04.
The 17:00 batch_failed_whole alert cannot be answered for at all, because the
container that would have logged it was recreated 56 minutes later.
"""

from typing import Any

import pytest

from api import db
from tasks import health as health_task


@pytest.fixture
def alert_row():
    row = db.query_one(
        "INSERT INTO health_alerts (kind, subject, severity, message, detail) "
        "VALUES ('test_kind', 'test-notify', 'warning', 'msg', %s) RETURNING id",
        (db.jsonb({}),),
    )
    return row["id"]


def _fresh(alert_id: int) -> list[dict[str, Any]]:
    return [{"id": alert_id, "severity": "warning", "message": "msg"}]


def _notified(alert_id: int):
    return db.query_one("SELECT notified_at FROM health_alerts WHERE id = %s", (alert_id,))[
        "notified_at"
    ]


def test_a_delivered_alert_is_recorded(alert_row, monkeypatch):
    monkeypatch.setattr("api.outbound_mail.missing", list)
    monkeypatch.setattr("api.outbound_mail.send_health_alert", lambda to, alerts: None)
    monkeypatch.setattr(db, "query", lambda *a, **k: [{"email": "admin@example.com"}])
    health_task._notify(_fresh(alert_row))
    assert _notified(alert_row) is not None


def test_a_relay_with_no_sender_leaves_it_unrecorded(alert_row, monkeypatch, caplog):
    """Mail has no default sender: a host with a relay but no
    JOBTRACKER_MAIL_FROM sends nothing and names the variable it lacks."""
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS"):
        monkeypatch.setattr(f"api.outbound_mail.{name}", "set")
    monkeypatch.setattr("api.outbound_mail.MAIL_FROM", "")
    sent: list[str] = []
    monkeypatch.setattr("api.outbound_mail.send_health_alert", lambda to, alerts: sent.append(to))
    monkeypatch.setattr(db, "query", lambda *a, **k: [{"email": "admin@example.com"}])
    health_task._notify(_fresh(alert_row))
    assert sent == []
    assert _notified(alert_row) is None
    assert "JOBTRACKER_MAIL_FROM unset" in caplog.text


def test_a_failed_send_leaves_it_unrecorded(alert_row, monkeypatch):
    def boom(to, alerts):
        raise RuntimeError("smtp refused")

    monkeypatch.setattr("api.outbound_mail.missing", list)
    monkeypatch.setattr("api.outbound_mail.send_health_alert", boom)
    monkeypatch.setattr(db, "query", lambda *a, **k: [{"email": "admin@example.com"}])
    health_task._notify(_fresh(alert_row))
    assert _notified(alert_row) is None


def test_no_admins_leaves_it_unrecorded(alert_row, monkeypatch, caplog):
    monkeypatch.setattr("api.outbound_mail.missing", list)
    monkeypatch.setattr(db, "query", lambda *a, **k: [])
    health_task._notify(_fresh(alert_row))
    assert _notified(alert_row) is None
    assert "no admins with an address" in caplog.text


def test_alerts_go_to_the_configured_admin_groups(alert_row, monkeypatch):
    """The recipients come from JOBTRACKER_ADMIN_GROUPS, not a literal group name.
    A member of only the default group must not be mailed once it is renamed."""
    from api import identity
    from tests import factories as f

    f.make_user(email="ops@example.com", groups=["ops"])
    f.make_user(email="old@example.com", groups=["jobtracker-admins"])
    monkeypatch.setattr(identity, "ADMIN_GROUPS", frozenset({"ops"}))
    sent: list[str] = []
    monkeypatch.setattr("api.outbound_mail.missing", list)
    monkeypatch.setattr("api.outbound_mail.send_health_alert", lambda to, alerts: sent.append(to))
    health_task._notify(_fresh(alert_row))
    assert sent == ["ops@example.com"]
