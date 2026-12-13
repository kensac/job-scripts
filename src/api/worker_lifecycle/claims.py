"""Claim eligible tasks and recover claims left by a lost worker."""

from __future__ import annotations

from typing import Any

from api import db, embedding_settings, hosts, metrics, task_history, telemetry
from api.config_keys.fleet import TASK_HEARTBEAT_TIMEOUT_MINUTES, TASK_MAX_ATTEMPTS
from api.queue import RETRIES_SPENT
from api.sources import cadence
from api.task_priority import CLAIM_HEAD_START
from api.worker_lifecycle import capabilities
from core import payload_versions
from core.env import WORKER_NAME, env_list
from tasks.registry import HANDLERS


# Which task kinds this worker claims; lets small fleet hosts (e.g. an rpi, or
# a 1GB free-tier VM that cannot run chromium) opt out of scrape-heavy work.
#
# Two knobs, because they fail in opposite directions and the right one depends
# on WHY a host is limited:
#
#   JOBTRACKER_WORKER_KINDS         allowlist - claim ONLY these
#   JOBTRACKER_WORKER_EXCLUDE_KINDS denylist  - claim everything EXCEPT these
#
# An allowlist fails closed: add a kind next month and a host pinned to an
# allowlist silently never runs it. That has bitten this fleet twice, which is
# why a desktop host was capped with concurrency limits instead. A denylist
# fails open: a new kind runs everywhere by default and only the named ones are
# excluded. Prefer the denylist for a host limited by hardware, the allowlist
# for a host deliberately pinned to one job.
#
# Both set is not an error and not a precedence fight: the allowlist restricts
# and the denylist then subtracts, so the result is what both agree on. Order
# of evaluation cannot change the answer, which is the property that makes it
# safe to set both without reasoning about which wins.
def _kinds_clause(kinds: list[str], exclude: list[str]) -> str:
    """The WHERE fragment that narrows what this worker will claim."""
    clause = "AND kind = ANY(%(kinds)s)" if kinds else ""
    if exclude:
        clause += " AND NOT (kind = ANY(%(exclude)s))"
    return clause


WORKER_KINDS = env_list("JOBTRACKER_WORKER_KINDS")
EXCLUDE_KINDS = env_list("JOBTRACKER_WORKER_EXCLUDE_KINDS")


def excluded_kinds() -> list[str]:
    """The kinds this worker refuses now: its host's denylist, and the kinds
    it has nothing to run with. Embedding needs the instance's endpoint or
    llama-servers of the host's own (api.embedding_settings.unmet), and the
    endpoint is a setting, so this is read at each claim and reported with
    each beat; no denylist has to name the kind on every host that cannot
    run it, and a new host that cannot cannot claim and fail it. A kind that
    needs a secret this host lacks waits for a live worker that holds it
    (api.worker_lifecycle.capabilities)."""
    return EXCLUDE_KINDS + embedding_settings.unmet() + capabilities.refused(WORKER_NAME)


# The order eligible tasks are claimed in: by age, except that a scheduled
# source pull counts as created one of its source's own intervals later, and
# a task a person is waiting on counts as due a head start earlier
# (api.task_priority, which says why and why bulk work is not starved).
#
# A scheduled pull is the task whose payload names a host (the key api.hosts
# paces on); the hourly scheduler makes one per active source at once, about
# hundreds of them, and nothing else fans out like that. Every other kind is
# at most one pending task per key. Plain id order put each burst of pulls
# ahead of whatever came after it: on 2026-10-10 a poll_batches created at
# 05:11 waited 95 minutes behind 240 pulls and 115 board recomputes, so paid
# batches sat uncollected.
#
# The shift is the source's pull interval (api.sources.cadence): a pull that waits that long
# has missed one pull of its own, and the scheduler makes no second one while
# it is pending, so nothing stacks. It bounds the wait too: a pull created at T
# is claimed before any background task created after T plus its interval. A
# source pull a person asked for carries no host and is not shifted.
#
# A deferred task counts from when it is due again, not from when it was
# made. A refused pull is deferred five seconds; counted from its creation it
# was again the oldest, so every slot the host opened went to the same refused
# tenant: from 2026-11-16 Workday's slot went to gdit about every 15 minutes
# while 727 other Workday pulls waited, kohls among them answering 200.
#
# A scalar subquery, not a join, so FOR UPDATE locks only the task row and
# never a sources row that admission locks.
CLAIM_ORDER = f"""
    GREATEST(created_at, not_before) + CASE WHEN payload ? 'host' THEN COALESCE(
        (SELECT make_interval(hours => {cadence.INTERVAL_SQL}) FROM sources s
          WHERE s.name = tasks.payload->>'source'), interval '0') ELSE interval '0' END
      - {CLAIM_HEAD_START},
    id"""


def payload_reads() -> dict[str, list[int]]:
    """The payload versions of each kind this image has a handler for and
    reads: what it claims, and what it reports on its heartbeat for the
    queue detectors."""
    return payload_versions.readable(HANDLERS)


_READABLE = payload_versions.readable_sql("%(payload_reads)s::jsonb", "tasks")


def claim_task(worker_name: str, too_heavy: list[str] | None = None) -> dict[str, Any] | None:
    """Claim the next eligible pending task for this worker, or None.

    Only kinds this image has a handler for, at a payload version that
    handler reads (core.payload_versions). A roll goes host by host, and a
    host still on the old image sees what a rolled host enqueued: on
    2026-09-05 one host claimed the first classify_locations task and failed
    it terminally as an unknown kind, in the seconds before its own deploy.
    A task this worker cannot read waits for a worker that can.

    `too_heavy` names kinds that need more slots than a worker running several
    tasks has free; they wait for a worker, or a moment, with the room."""
    exclude = excluded_kinds() + (too_heavy or [])
    kinds_clause = _kinds_clause(WORKER_KINDS, exclude)
    return db.query_one(
        task_history.recorded(
            f"""
            UPDATE tasks SET status = 'running', started_at = now(),
                             last_heartbeat = now(), attempts = attempts + 1,
                             worker = %(worker)s
            WHERE id = (SELECT id FROM tasks WHERE status = 'pending'
                          AND {_READABLE} {kinds_clause}
                          -- Not before its time, and not against a host whose
                          -- slot for this address is still closed, or whose
                          -- request rate has this address's pulls booked
                          -- (api.hosts).
                          AND (not_before IS NULL OR not_before <= now())
                          AND NOT EXISTS (
                              SELECT 1 FROM host_budget b
                              WHERE b.host = tasks.payload->>'host'
                                AND b.egress_group = %(egress)s
                                AND (b.next_allowed_at > now() OR b.pulls_open_at > now()))
                          -- Nor a pull this address was refused, which another
                          -- address can make (tasks.ingest.refused_here).
                          AND NOT (COALESCE(tasks.payload->'refused_by', '[]'::jsonb)
                                   ? %(egress)s)
                        ORDER BY {CLAIM_ORDER} LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id, kind, payload, payload_version, attempts, worker,
                      {RETRIES_SPENT} AS retries_spent
            """,
            "claimed",
        ),
        {
            "payload_reads": db.jsonb(payload_reads()),
            "kinds": WORKER_KINDS,
            "exclude": exclude,
            "worker": worker_name,
            "egress": hosts.EGRESS_GROUP,
            **cadence.params(),
        },
    )


def reap_stale_tasks(worker_name: str) -> None:
    """Recover tasks whose worker died mid-run (deploy, crash, OOM): heartbeat
    goes stale -> requeue up to task_max_attempts, then fail permanently.

    A task failed here keeps its batch_ids, for the reason finish() keeps a
    failed task's: the batches they name were never collected."""
    limits = {
        "attempts": TASK_MAX_ATTEMPTS.read(),
        "minutes": TASK_HEARTBEAT_TIMEOUT_MINUTES.read(),
    }
    requeued = db.execute_count(
        task_history.recorded(
            f"""
            UPDATE tasks SET status = 'pending', started_at = NULL, last_heartbeat = NULL
            WHERE status = 'running' AND {RETRIES_SPENT} < %(attempts)s
              AND COALESCE(last_heartbeat, started_at) < now() - make_interval(mins => %(minutes)s)
            RETURNING id, worker, attempts
            """,
            "reaped",
        ),
        limits,
    )
    if requeued:
        metrics.REAPER_REQUEUES.inc(requeued)
        # A reaped task is a worker that died mid-run, which no exception
        # handler on that worker could record. The reaper is the only witness.
        telemetry.capture("tasks_reaped", properties={"requeued": requeued, "worker": worker_name})
    lost = db.execute_count(
        task_history.recorded(
            f"""
            UPDATE tasks SET status = 'failed', finished_at = now(),
                             error = 'worker lost (heartbeat timeout after '
                                     || {RETRIES_SPENT} || ' attempts)'
            WHERE status = 'running' AND {RETRIES_SPENT} >= %(attempts)s
              AND COALESCE(last_heartbeat, started_at) < now() - make_interval(mins => %(minutes)s)
            RETURNING id, worker, attempts, error
            """,
            "failed",
            detail=("error",),
        ),
        limits,
    )
    if lost:
        telemetry.capture("tasks_lost", properties={"failed": lost, "worker": worker_name})
