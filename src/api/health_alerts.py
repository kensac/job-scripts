"""The one writer of `health_alerts`: open or refresh an alert, resolve one,
and stamp the ones mailed.

An alert is a condition that is true now, one open row per kind and subject
(`uq_health_alerts_open`). Two kinds of writer raise them: the health
detectors (`api.health.alerts` records each run's findings) and the model
calls that learn a provider is out of credit (`api.model_fallback`), which
sit a band below the detectors and so cannot go through them. Both open,
refresh and resolve here, so every alert's opening and resolution is
captured as the same event whoever raised it; the health task stamps what it
mailed.
"""

from __future__ import annotations

from typing import Any

from api import db, telemetry

_OPEN = """
    INSERT INTO health_alerts (kind, subject, severity, message, detail)
    VALUES (%(kind)s, %(subject)s, %(severity)s, %(message)s, %(detail)s)
    ON CONFLICT (kind, subject) WHERE resolved_at IS NULL
"""
_OPEN_OR_RESTATE = (
    _OPEN
    + """DO UPDATE SET last_seen = now(), message = EXCLUDED.message,
                  detail = EXCLUDED.detail, severity = EXCLUDED.severity
    RETURNING id, (xmax = 0) AS is_new"""
)
_OPEN_OR_TOUCH = _OPEN + "DO UPDATE SET last_seen = now() RETURNING id, (xmax = 0) AS is_new"


def open_or_refresh(
    kind: str,
    subject: str,
    severity: str,
    message: str,
    detail: Any,
    *,
    restate: bool = True,
) -> int | None:
    """Open an alert for this kind and subject, or refresh the open one.

    A refresh moves `last_seen`; with `restate` it also replaces the
    message, detail and severity with these, and without it the alert keeps
    the words it opened with. Returns the new alert's id when this opened
    it, and None when it refreshed one, so a caller notifies only once per
    condition."""
    row = db.query_one(
        _OPEN_OR_RESTATE if restate else _OPEN_OR_TOUCH,
        {
            "kind": kind,
            "subject": subject,
            "severity": severity,
            "message": message,
            "detail": db.jsonb(detail),
        },
    )
    if not (row and row["is_new"]):
        return None
    # The condition's timeline beside the raw failures: an alert opening is
    # an event too, so the error tracker can show what was wrong when the
    # tracebacks started.
    telemetry.capture(
        "alert_opened",
        properties={
            "kind": kind,
            "subject": subject,
            "severity": severity,
            "alert_id": row["id"],
        },
    )
    return row["id"]


def resolve(ids: list[int]) -> None:
    """Resolve these alerts now."""
    rows = db.query(
        "UPDATE health_alerts SET resolved_at = now() WHERE id = ANY(%s) "
        "RETURNING id, kind, subject",
        (ids,),
    )
    for row in rows:
        _resolved(row)


def resolve_open(kind: str, subject: str) -> list[int]:
    """Resolve the open alert for this kind and subject, if there is one.
    Returns the ids it resolved."""
    rows = db.query(
        "UPDATE health_alerts SET resolved_at = now() "
        "WHERE kind = %s AND subject = %s AND resolved_at IS NULL "
        "RETURNING id, kind, subject",
        (kind, subject),
    )
    for row in rows:
        _resolved(row)
    return [row["id"] for row in rows]


def mark_notified(ids: list[int]) -> None:
    """Stamp these alerts mailed, keeping the first stamp of any already
    mailed."""
    db.execute(
        "UPDATE health_alerts SET notified_at = now() WHERE id = ANY(%s) AND notified_at IS NULL",
        (ids,),
    )


def _resolved(row: dict[str, Any]) -> None:
    telemetry.capture(
        "alert_resolved",
        properties={"kind": row["kind"], "subject": row["subject"], "alert_id": row["id"]},
    )
