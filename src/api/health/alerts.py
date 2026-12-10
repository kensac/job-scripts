"""Recording what the detectors found as alerts: open or refresh one per
finding, and resolve the ones that stopped firing."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from api import db, telemetry
from api.health.detectors import OWNERS, DetectionRun, owner

# How long a condition must go undetected before it is considered over. A
# detector stops firing when it stops being EVALUABLE (sample count dipped
# under the floor, the 24h window rolled past the event) at least as often as
# when the condition ends; resolving on the first miss makes those alerts
# reopen an hour later and re-notify. Re-firing inside the grace period just
# refreshes the open row, so no second email goes out.
RESOLVE_GRACE = "3 hours"


def record(run: DetectionRun | Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upserts open alerts and auto-resolves ones that stopped firing. Returns
    only the newly-opened alerts, so notification never repeats for a condition
    that is merely still true."""
    if isinstance(run, DetectionRun):
        found = run.findings
        successful = {outcome.name for outcome in run.outcomes if outcome.succeeded}
        resolve_unknown = False
    else:
        # Compatibility for callers recording a deliberate synthetic finding.
        # Detector execution always passes DetectionRun and therefore retains
        # the distinction between a clear result and an evaluation failure.
        found = list(run)
        successful = set(OWNERS.values())
        resolve_unknown = True
    fresh = _open_or_refresh(found)
    _resolve_stopped(
        {(f["kind"], f["subject"]) for f in found}, successful, resolve_unknown=resolve_unknown
    )
    return fresh


def _open_or_refresh(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open an alert per finding, or refresh the open one for its kind and
    subject. Returns the findings that opened a new alert, with its id."""
    fresh: list[dict[str, Any]] = []
    for f in found:
        row = db.query_one(
            """
            INSERT INTO health_alerts (kind, subject, severity, message, detail)
            VALUES (%(kind)s, %(subject)s, %(severity)s, %(message)s, %(detail)s)
            ON CONFLICT (kind, subject) WHERE resolved_at IS NULL
            DO UPDATE SET last_seen = now(), message = EXCLUDED.message,
                          detail = EXCLUDED.detail, severity = EXCLUDED.severity
            RETURNING id, (xmax = 0) AS is_new
            """,
            {
                "kind": f["kind"],
                "subject": f["subject"],
                "severity": f["severity"],
                "message": f["message"],
                "detail": db.jsonb(f["detail"]),
            },
        )
        if row and row["is_new"]:
            fresh.append({**f, "id": row["id"]})
            # The condition's timeline beside the raw failures: a detector
            # opening is an event too, so the error tracker can show what
            # was wrong when the tracebacks started.
            telemetry.capture(
                "alert_opened",
                properties={
                    "kind": f["kind"],
                    "subject": f["subject"],
                    "severity": f["severity"],
                    "alert_id": row["id"],
                },
            )
    return fresh


def _task_no_longer_running(alert: dict[str, Any]) -> bool:
    """A stalled-progress alert names a task id; it is over once that task
    stops running, without waiting out the grace period."""
    return (
        alert["kind"] == "task_progress_stalled"
        and alert["subject"].isdigit()
        and not db.query_one(
            "SELECT 1 FROM tasks WHERE id=%s AND status='running'",
            (int(alert["subject"]),),
        )
    )


def _resolve_stopped(
    seen: set[tuple[str, str]], successful: set[str], *, resolve_unknown: bool
) -> None:
    """Resolve open alerts that were not seen this run and have stopped firing,
    when the detector that owns them ran cleanly."""
    # Resolve only after RESOLVE_GRACE of silence. A detector goes quiet when
    # it stops being evaluable as readily as when the condition ends, and
    # resolving on the first miss turns that into an alert that reopens next
    # hour and mails again. last_seen is refreshed by the upsert above, so a
    # condition that is still firing never ages into this.
    open_rows = db.query(
        "SELECT id, kind, subject, last_seen < now() - %s::interval AS past_grace "
        "FROM health_alerts WHERE resolved_at IS NULL "
        "AND (last_seen < now() - %s::interval OR kind='task_progress_stalled')",
        (RESOLVE_GRACE, RESOLVE_GRACE),
    )
    stale = [
        r
        for r in open_rows
        if (r["kind"], r["subject"]) not in seen
        and (r["past_grace"] or _task_no_longer_running(r))
        # Unknown ownership is not evidence of recovery. A newly added alert
        # kind must declare its detector before the recorder may auto-resolve
        # it; preserving an alert is safer than manufacturing a false clear.
        and (
            owner(r["kind"], r["subject"]) in successful
            or (resolve_unknown and owner(r["kind"], r["subject"]) is None)
        )
    ]
    if stale:
        db.execute(
            "UPDATE health_alerts SET resolved_at = now() WHERE id = ANY(%s)",
            ([r["id"] for r in stale],),
        )
        for r in stale:
            telemetry.capture(
                "alert_resolved",
                properties={"kind": r["kind"], "subject": r["subject"], "alert_id": r["id"]},
            )
