"""Data-health detectors, their shared vocabulary, and alert recording.

`detect` runs the source, board, queue, fleet, silent-task, mail, task model
key, provider money and newer-release detectors separately. The fleet section reports only
in fleet mode (api.fleet_mode). A failure in one detector becomes its own
finding and does not stop the others. This package re-exports the health API used by callers.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from api import db, telemetry
from api.health.billing import detect_provider_money
from api.health.boards import _detect_boards
from api.health.evidence import WORKER_FRESH
from api.health.fleet import _detect_fleet
from api.health.mail import _detect_mail
from api.health.queue import _detect_queue
from api.health.releases import _detect_release
from api.health.silent import _detect_silent
from api.health.sources import _detect_sources
from api.health.subjects import (
    SUBJECT_HOST,
    SUBJECT_PROVIDER_USER,
    SUBJECT_PURPOSE,
    SUBJECT_SOURCE,
    SUBJECT_TASK,
    SUBJECT_TASK_KIND,
    SUBJECT_WORKER,
    subject_kind_for,
)
from api.health.task_models import _detect_task_models

__all__ = [
    "RESOLVE_GRACE",
    "SUBJECT_HOST",
    "SUBJECT_PROVIDER_USER",
    "SUBJECT_PURPOSE",
    "SUBJECT_SOURCE",
    "SUBJECT_TASK",
    "SUBJECT_TASK_KIND",
    "SUBJECT_WORKER",
    "WORKER_FRESH",
    "DetectionRun",
    "DetectorOutcome",
    "detect",
    "record",
    "subject_kind_for",
]

logger = logging.getLogger(__name__)

# How long a condition must go undetected before it is considered over. A
# detector stops firing when it stops being EVALUABLE (sample count dipped
# under the floor, the 24h window rolled past the event) at least as often as
# when the condition ends; resolving on the first miss makes those alerts
# reopen an hour later and re-notify. Re-firing inside the grace period just
# refreshes the open row, so no second email goes out.
RESOLVE_GRACE = "3 hours"


@dataclass(frozen=True)
class DetectorOutcome:
    name: str
    findings: tuple[dict[str, Any], ...]
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None


class DetectionRun(list[dict[str, Any]]):
    """List-compatible findings plus the outcome of every detector section."""

    def __init__(self, outcomes: tuple[DetectorOutcome, ...]):
        self.outcomes = outcomes
        super().__init__(finding for outcome in outcomes for finding in outcome.findings)

    @property
    def findings(self) -> list[dict[str, Any]]:
        return list(self)

    @property
    def failed_detectors(self) -> list[str]:
        return [outcome.name for outcome in self.outcomes if not outcome.succeeded]


_OWNERS = {
    "ats_text_collapse": "_detect_sources",
    "extraction_failing": "_detect_sources",
    "postings_need_browser": "_detect_sources",
    "oauth_token_invalid": "_detect_sources",
    "batch_parked_too_long": "_detect_sources",
    "batch_failed_whole": "_detect_sources",
    "ingest_failing": "_detect_boards",
    # No longer opened (sources_switched_off lists them all); owned so the
    # ones still open resolve.
    "source_switched_off": "_detect_boards",
    "sources_switched_off": "_detect_boards",
    "ingest_format_failing": "_detect_boards",
    "sources_never_produced": "_detect_boards",
    "sources_unreached": "_detect_boards",
    "ingest_host_failing": "_detect_boards",
    "source_feed_empty": "_detect_boards",
    "source_pattern_admits_all": "_detect_boards",
    "source_pattern_excludes_all": "_detect_boards",
    "worker_fetches_failing": "_detect_fleet",
    "resolver_bypassed": "_detect_sources",
    "queue_stalled": "_detect_fleet",
    "ingest_backlog": "_detect_queue",
    "ingest_pulls_overdue": "_detect_queue",
    "fleet_mixed_release": "_detect_fleet",
    "sweep_did_nothing": "_detect_silent",
    "task_progress_invalid": "_detect_silent",
    "task_progress_stalled": "_detect_silent",
    "task_kind_failing": "_detect_silent",
    "task_requeued_forever": "_detect_silent",
    "address_blocked_by_host": "_detect_fleet",
    "alerts_unnotified": "_detect_silent",
    "mail_pointer_stale": "_detect_mail",
    "task_model_unkeyed": "_detect_task_models",
    "openai_balance_low": "_detect_openai_money",
    "anthropic_balance_low": "_detect_anthropic_money",
    "release_available": "_detect_release",
}


def _owner(kind: str, subject: str) -> str | None:
    if kind.endswith("_rate_spike"):
        return "_detect_sources"
    if kind == "detector_failed":
        return subject
    return _OWNERS.get(kind)


def detect() -> DetectionRun:
    """Compares the last 24h against the preceding week, per source, looking for
    the shapes that mean 'something upstream changed' rather than 'the job
    market moved'. Everything here is deliberately relative to each source's
    own baseline. Absolute thresholds would fire constantly on sources that
    are legitimately mostly-closed or legitimately short."""
    outcomes: list[DetectorOutcome] = []

    # Each section on its own: on 2026-09-04 three detectors failed in three
    # ways on one day, the exception took the whole task down, and the open
    # alerts auto-resolved because nothing re-observed them. A raising
    # detector looked exactly like all clear. Now it is an alert of its own.
    sections = (
        ("_detect_sources", _detect_sources),
        ("_detect_boards", _detect_boards),
        ("_detect_queue", _detect_queue),
        ("_detect_fleet", _detect_fleet),
        ("_detect_silent", _detect_silent),
        ("_detect_mail", _detect_mail),
        ("_detect_task_models", _detect_task_models),
        # One section per provider, so one provider's unreadable billing
        # never hides the other's money running out.
        ("_detect_openai_money", lambda: detect_provider_money("openai")),
        ("_detect_anthropic_money", lambda: detect_provider_money("anthropic")),
        ("_detect_release", _detect_release),
    )
    for name, section in sections:
        try:
            outcomes.append(DetectorOutcome(name, tuple(section())))
        except Exception as exc:
            logger.exception(f"health detector {name} raised")
            finding = {
                "kind": "detector_failed",
                "subject": name,
                "severity": "critical",
                "message": (
                    f"{name} raised {type(exc).__name__}: {str(exc)[:200]}. "
                    "Every alert it owns is unobserved until it runs again."
                ),
                "detail": {"error": str(exc)},
            }
            outcomes.append(DetectorOutcome(name, (finding,), error=f"{type(exc).__name__}: {exc}"))
    return DetectionRun(tuple(outcomes))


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
        successful = set(_OWNERS.values())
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
            _owner(r["kind"], r["subject"]) in successful
            or (resolve_unknown and _owner(r["kind"], r["subject"]) is None)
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
