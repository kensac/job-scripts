"""Work that reported success while doing nothing."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from api import budget, db
from api.health.evidence import (
    WORKER_FRESH,
    _int_from,
)
from api.queue import RETRIES_SPENT

logger = logging.getLogger(__name__)


# The sweeps whose "done" is a row written. A poll that finds no batch
# terminal and a mail sync with nothing new both finish done with 0 of N and
# are right to; on 2026-09-06 they opened 463 and 5 warnings between them.
SWEEP_KINDS = frozenset(
    {
        "extract_comp",
        "extract_requirements",
        "verify_new",
        "reverify_chunk",
        "run_filter_chunk",
        "run_filter_batch_chunk",
        "run_managed_board_batch",
        "classify_locations",
        "classify_mail",
        "embed_postings_batch",
        "embed_postings_local",
        "fetch_missing_content",
        "backfill_mail_pointers",
    }
)


def _empty_sweeps() -> list[dict[str, Any]]:
    """Sweeps that finished done with work in front of them and none written.

    Each of SWEEP_KINDS counts a line done only when its row lands, so a done
    task at 0 of N wrote nothing."""
    return [
        {
            "kind": "sweep_did_nothing",
            "subject": r["kind"],
            "severity": "warning",
            "message": (
                f"{r['n']} {r['kind']} sweep(s) in 24h finished done with up to "
                f"{r['total']} items in front of them and none completed (latest task "
                f"{r['task_id']}). The work was selected, paid for if batched, and "
                "nothing was written."
            ),
            "detail": dict(r),
        }
        for r in db.query(
            f"""
            SELECT kind, COUNT(*) AS n, MAX(id) AS task_id,
                   MAX({_int_from("progress", "total")}) AS total
            FROM tasks
            WHERE status = 'done' AND finished_at > now() - interval '24 hours'
              AND {_int_from("progress", "total")} > 0 AND {_int_from("progress", "done")} = 0
              AND kind = ANY(%(kinds)s)
            GROUP BY kind
            """,
            {"kinds": sorted(SWEEP_KINDS)},
        )
    ]


def _invalid_task_progress() -> list[dict[str, Any]]:
    # A completed sweep with work selected must provide a numeric, internally
    # consistent outcome. Missing progress is unknown, not evidence that the
    # sweep succeeded or failed, so it gets its own alert rather than being
    # folded into sweep_did_nothing.
    return [
        {
            "kind": "task_progress_invalid",
            "subject": r["kind"],
            "severity": "warning",
            "message": (
                f"{r['n']} completed {r['kind']} task(s) in 24h reported invalid progress; "
                f"the latest was task {r['task_id']}. Its completed-row count cannot be "
                "determined until the handler's progress reporting is fixed."
            ),
            "detail": dict(r),
        }
        for r in db.query(
            f"""
            WITH invalid AS (
                SELECT id, kind, {_int_from("progress", "total")} AS total,
                       {_int_from("progress", "done")} AS done
                FROM tasks
                WHERE status = 'done' AND finished_at > now() - interval '24 hours'
                  AND {_int_from("progress", "total")} > 0
                  AND (
                      {_int_from("progress", "done")} IS NULL
                      OR {_int_from("progress", "done")} < 0
                      OR {_int_from("progress", "done")} > {_int_from("progress", "total")}
                  )
                  AND kind = ANY(%(kinds)s)
            )
            SELECT DISTINCT ON (kind) kind, COUNT(*) OVER (PARTITION BY kind) AS n,
                   id AS task_id, total, done
            FROM invalid ORDER BY kind, id DESC
            """,
            {"kinds": sorted(SWEEP_KINDS)},
        )
    ]


def _stalled_tasks() -> list[dict[str, Any]]:
    # Silence is measured from the later of the last progress change and the
    # current claim. progress_at survives a park, a graceful release and a
    # reaper requeue, so a resumed task otherwise inherits the hours it spent
    # waiting on a provider batch or in the queue and reads as stalled the
    # moment it is claimed again. Waiting on a provider batch is
    # `awaiting_batch`, not `running`, and is never judged here.
    #
    # A result acknowledged is a row landed, so a task consuming collected
    # batch results is advancing whatever its progress says. Every
    # task_progress_stalled from 2026-11-26 to 2026-12-02 was a verify_new
    # writing a large batch's results (3,381 at about 43 a minute on
    # 12-01) with progress reported only once the last had landed.
    stall_minutes = int(db.get_config("task_progress_stall_minutes"))
    return [
        {
            "kind": "task_progress_stalled",
            "subject": str(r["id"]),
            "severity": "critical",
            "message": (
                f"task {r['id']} ({r['kind']}) on {r['worker']} has a fresh heartbeat but "
                f"has not advanced for {r['stale_minutes']:.0f} minutes, past the "
                f"{stall_minutes}-minute limit. Inspect the handler, then cancel or retry "
                "the task if it cannot make progress."
            ),
            "detail": {
                "id": r["id"],
                "kind": r["kind"],
                "worker": r["worker"],
                "progress": r["progress"],
                "stale_minutes": round(float(r["stale_minutes"]), 1),
                "stall_minutes": stall_minutes,
            },
        }
        for r in db.query(
            """
            SELECT id, kind, worker, progress,
                   EXTRACT(EPOCH FROM now() - advanced_at) / 60 AS stale_minutes
            FROM (
                SELECT t.id, t.kind, t.worker, t.progress,
                       GREATEST(
                           t.progress_at,
                           t.started_at,
                           (SELECT max(r.consumed_at) FROM batch_result_receipts r
                            WHERE r.task_id = t.id)
                       ) AS advanced_at
                FROM tasks t
                WHERE t.status = 'running'
                  AND t.last_heartbeat > now() - %(fresh)s::interval
            ) running
            WHERE advanced_at < now() - make_interval(mins => %(stall)s)
            """,
            {"fresh": WORKER_FRESH, "stall": stall_minutes},
        )
    ]


def _failing_task_kinds() -> list[dict[str, Any]]:
    # A kind failing repeatedly. ingest_source has its own per-board and
    # per-host detectors; everything else failed in silence: a rotated
    # encryption key fails probe_credentials three times an hour with no
    # invalid_at and no alert. BUDGET_EXCEEDED is the one canonical policy
    # refusal stored as a failed task: retrying it cannot succeed until the
    # allowance changes, and the budget surface already explains that action.
    return [
        {
            "kind": "task_kind_failing",
            "subject": r["kind"],
            "severity": "critical",
            "message": (
                f"{r['n']} {r['kind']} tasks failed in 3h; last error: {r['sample_error'] or ''}"
            ),
            "detail": dict(r),
        }
        for r in db.query(
            """
            SELECT kind, COUNT(*) AS n, MAX(LEFT(error, 200)) AS sample_error
            FROM tasks
            WHERE status = 'failed' AND finished_at > now() - interval '3 hours'
              AND kind <> 'ingest_source'
              AND COALESCE(error, '') NOT LIKE %(budget_exceeded)s
            GROUP BY kind HAVING COUNT(*) >= 3
            """,
            {"budget_exceeded": budget.BUDGET_EXCEEDED + "%"},
        )
    ]


def _requeued_forever_tasks() -> list[dict[str, Any]]:
    # A task the reaper keeps handing back. A graceful exit requeues with
    # attempts - 1, so a task that kills its worker every run never reaches
    # the attempt ceiling and never fails. Counted as retries spent, not
    # claims: a batch task's resume is a claim and not a retry.
    return [
        {
            "kind": "task_requeued_forever",
            "subject": str(r["id"]),
            "severity": "warning",
            "message": (
                f"task {r['id']} ({r['kind']}) is on attempt {r['attempts']} and has "
                f"been in the queue since {r['created_at']:%Y-%m-%d %H:%M}. Nothing "
                "ends a task that keeps coming back."
            ),
            "detail": {"id": r["id"], "kind": r["kind"], "attempts": r["attempts"]},
        }
        for r in db.query(
            f"""
            SELECT id, kind, {RETRIES_SPENT} AS attempts, created_at
            FROM tasks
            WHERE status IN ('pending', 'running') AND {RETRIES_SPENT} >= 3
              AND created_at < now() - interval '6 hours'
            """
        )
    ]


def _blocked_host_addresses() -> list[dict[str, Any]]:
    # An address a host has shut out: refused repeatedly, never accepted. The
    # budget cannot open it and the work flows to the other addresses, but a
    # person should know one lane is dead against one host.
    from api import hosts as _hosts

    return [
        {
            "kind": "address_blocked_by_host",
            "subject": r["host"],
            "severity": "warning",
            "message": (
                f"{r['host']} has refused every pull from {', '.join(r['addresses'])} "
                f"({r['refused']} refusals, nothing accepted). Other addresses carry "
                "its boards; this one needs a different exit or to be left alone."
            ),
            "detail": {"host": r["host"], "addresses": list(r["addresses"])},
        }
        for r in db.query(
            """
            SELECT host, array_agg(egress_group ORDER BY egress_group) AS addresses,
                   sum(refused) AS refused
            FROM host_budget WHERE ok = 0 AND refused >= %(n)s
            GROUP BY host
            """,
            {"n": _hosts.BLOCKED_AFTER},
        )
    ]


def _unnotified_alerts() -> list[dict[str, Any]]:
    from api import mail
    from api.health.notifications import due_alerts

    if not db.get_config("health_alert_email_enabled") or not mail.configured():
        return []
    clock = db.query_one("SELECT now() AS now")
    assert clock is not None
    now = clock["now"]
    overdue = [
        a
        for a in due_alerts()
        if a["kind"] != "alerts_unnotified" and a["notification_due_at"] < now - timedelta(hours=1)
    ]
    if not overdue:
        return []
    oldest = min(a["notification_due_at"] for a in overdue)
    return [
        {
            "kind": "alerts_unnotified",
            "subject": "_notify",
            "severity": "warning",
            "message": (
                f"{len(overdue)} incident notification(s) are overdue, the oldest due "
                f"{oldest:%Y-%m-%d %H:%M}. Mail is configured, so the send "
                "itself is failing or no admin has an address."
            ),
            "detail": {"n": len(overdue)},
        }
    ]


def _detect_silent() -> list[dict[str, Any]]:
    """Work that reported success while doing nothing, from the audit of
    2026-09-05. Every check here is one indexed pass over tasks or the tiny
    health_alerts table, and every one can be made to fire in a test."""
    return [
        *_empty_sweeps(),
        *_invalid_task_progress(),
        *_stalled_tasks(),
        *_failing_task_kinds(),
        *_requeued_forever_tasks(),
        *_blocked_host_addresses(),
        *_unnotified_alerts(),
    ]
