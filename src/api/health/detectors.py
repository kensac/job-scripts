"""Every data-health detector, the alert kinds each owns, and running them.

`detect` runs the source, board, queue, fleet, silent-task, mail, task model
key, provider money and newer-release detectors separately. The fleet section
reports only in fleet mode (api.fleet). A failure in one detector becomes its
own finding and does not stop the others. `api.health.alerts` records what
they find.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from api.health.billing import detect_provider_money
from api.health.boards import _detect_boards
from api.health.fleet import _detect_fleet
from api.health.mail import _detect_mail
from api.health.queue import _detect_queue
from api.health.releases import _detect_release
from api.health.silent import _detect_silent
from api.health.sources import _detect_sources
from api.health.task_models import _detect_task_models

logger = logging.getLogger(__name__)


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


# The detector that owns each alert kind. Only a detector that ran cleanly
# may resolve the alerts it owns (api.health.alerts).
OWNERS = {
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
    "task_unreadable": "_detect_queue",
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


def owner(kind: str, subject: str) -> str | None:
    """The detector that owns an alert, or None for a kind none declares."""
    if kind.endswith("_rate_spike"):
        return "_detect_sources"
    if kind == "detector_failed":
        return subject
    return OWNERS.get(kind)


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
