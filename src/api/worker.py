"""The worker process: its main loop, its task slots, and the claims it holds.

`python -m api.worker` runs main(), which every housekeeping tick reaps lost
claims and schedules the cycle's tasks, then claims and runs tasks one at a
time or, when this host is given more than one slot, several at once.
Claiming, scheduling and running one task live in api.worker_lifecycle; the
handlers themselves live in src/tasks/.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import datetime
import logging
import os
import signal
import threading
import time
from queue import SimpleQueue
from typing import Any

from api import (
    db,
    fleet,
    hosts,
    metrics,
    schema,
    task_history,
    telemetry,
)
from api.config_keys.fleet import WORKER_MEMORY_RESERVE_MB, WORKER_TASK_SLOTS, WORKER_TASK_WEIGHTS
from api.queue import enqueue as enqueue
from api.worker_lifecycle import capabilities
from api.worker_lifecycle import claims as worker_claims
from api.worker_lifecycle import execution as worker_execution
from api.worker_lifecycle import scheduling as worker_scheduling
from api.worker_lifecycle.claims import WORKER_KINDS, excluded_kinds, payload_reads
from api.worker_lifecycle.claims import _kinds_clause as _kinds_clause
from api.worker_lifecycle.execution import _is_transient as _is_transient
from core import env, environment, pool
from core.env import WORKER_NAME
from core.payloads import stores as payload_stores
from tasks.registry import CHUNKS_FINISHED
from tasks.registry import HANDLERS as HANDLERS
from tasks.runtime import (
    AdaptiveLimiter,
    TaskClaim,
    available_memory_mb,
    reconcile_chunks,
    set_current_claim,
)
from tasks.runtime import (
    AwaitingBatch as AwaitingBatch,
)

logger = logging.getLogger(__name__)


# Seconds an idle worker waits before asking the queue again.
POLL_SECONDS = float(os.environ.get("JOBTRACKER_WORKER_POLL", "5"))
_managed_board_schedule_attempts = worker_scheduling._managed_board_schedule_attempts
schedule_ingest_cycle = worker_scheduling.schedule_ingest_cycle


def _claim_task(too_heavy: list[str] | None = None) -> dict[str, Any] | None:
    return worker_claims.claim_task(WORKER_NAME, too_heavy)


def reap_stale_tasks() -> None:
    worker_claims.reap_stale_tasks(WORKER_NAME)


# This host's own task slots, set by the host's config beside its name. Unlike
# a worker_task_slots entry it is known before the database is read, so the
# limit starts there rather than at one: from one, every deploy restarted each
# worker at one task and it climbed back a window of completions at a time.
# Unset, the worker reads worker_task_slots alone.
_TASK_SLOTS_ENV = os.environ.get("JOBTRACKER_TASK_SLOTS")
TASK_SLOTS = int(_TASK_SLOTS_ENV) if _TASK_SLOTS_ENV else None

# Every claim this process holds, by task id. A handler reads its own claim
# from the runtime contextvar, which is per task: each task runs in its own
# asyncio task, and a threaded one on its own loop in its own thread. A signal
# handler runs outside every one of those contexts, so the loop mirrors the
# claims here. Written under the lock by the thread that runs the task; the
# signal handler only copies it, because a signal can land while the lock is
# held on the very thread that would wait for it.
_in_flight: dict[int, TaskClaim] = {}
_in_flight_lock = threading.Lock()

# The adaptive limit of a worker running several tasks, for worker_status;
# None while it runs one at a time.
_task_limit: int | None = None


# Kept as a named constant so the test that pins this statement asserts against
# the statement itself: _graceful_exit calls os._exit(), so a test can never
# reach it, and a second copy in the test file would go green while this one
# drifted.
_REQUEUE_ON_EXIT_SQL = task_history.recorded(
    "UPDATE tasks SET status = 'pending', attempts = GREATEST(attempts - 1, 0), "
    "started_at = NULL, last_heartbeat = NULL "
    "WHERE id = %s AND status = 'running' AND worker = %s AND attempts = %s "
    "RETURNING id, worker, attempts",
    "released",
)


def _graceful_exit(signum: int, frame: Any) -> None:
    """Deploys must not leave in-flight tasks in 'running' limbo until the
    reaper times out: requeue every one immediately (chunks resume from cached
    verdicts) without burning an attempt, then exit. Not waited on: a pull can
    run half an hour and a deploy's stop grace is seconds, so a task left to
    finish is a task killed mid-write.

    Guarded by each claim: a deploy is exactly when a worker is most likely to
    have already lost a task to the reaper, and requeueing then would hand
    back a run another worker is midway through - while crediting it an attempt
    it never spent. One failed requeue leaves that task to the reaper and does
    not stop the others.
    """
    _release_all()
    os._exit(0)


def _release_all() -> None:
    for claim in _in_flight.copy().values():
        try:
            db.execute(_REQUEUE_ON_EXIT_SQL, (claim.task_id, claim.worker, claim.attempts))
            logger.info(f"SIGTERM: requeued task {claim.task_id}")
        except Exception:  # noqa: S110 - nothing may block exit, not even logging
            pass


# How often a busy worker proves it is alive.
#
# Bounded above by the two things that read the answer: the admin views call
# a worker gone after fleet.WORKER_FRESH (two minutes) without a beat, and
# the reaper requeues a task after task_heartbeat_timeout_minutes without one.
# Sixty seconds keeps the screen truthful with a beat of slack, and puts
# fifteen beats inside the default reaper window so losing several in a row
# still cannot orphan a live task. The config refuses a window under two beats.
HEARTBEAT_SECONDS = 60

# Captured at import, so the status upsert reports when this process came up,
# not when the row was first inserted: a roll must show as a new start.
_PROCESS_STARTED_AT = datetime.datetime.now(datetime.UTC)


def _report_worker_status() -> None:
    """Every task this worker holds, oldest first. current_task_id is the
    first of them, so a reader that asks only "idle or not" is unchanged."""
    held = sorted(_in_flight.copy())
    try:
        db.execute(
            """
            INSERT INTO worker_status
                (name, started_at, current_task_id, current_task_ids, task_limit, last_seen,
                 kinds, excluded_kinds, release, egress_group, browser,
                 browser_release, capabilities, capabilities_release, payload_reads,
                 payload_reads_release)
            VALUES (%(name)s, %(started)s, %(tid)s, %(tids)s, %(limit)s, now(), %(kinds)s,
                    %(excluded)s, %(release)s, %(egress)s, %(browser)s, %(release)s,
                    %(capabilities)s, %(release)s, %(payload_reads)s, %(release)s)
            ON CONFLICT (name) DO UPDATE SET
                started_at = EXCLUDED.started_at,
                current_task_id = EXCLUDED.current_task_id,
                current_task_ids = EXCLUDED.current_task_ids,
                task_limit = EXCLUDED.task_limit, last_seen = now(),
                kinds = EXCLUDED.kinds, excluded_kinds = EXCLUDED.excluded_kinds,
                release = EXCLUDED.release, egress_group = EXCLUDED.egress_group,
                browser = EXCLUDED.browser,
                browser_release = EXCLUDED.browser_release,
                capabilities = EXCLUDED.capabilities,
                capabilities_release = EXCLUDED.capabilities_release,
                payload_reads = EXCLUDED.payload_reads,
                payload_reads_release = EXCLUDED.payload_reads_release,
                peer_seen_at = CASE WHEN EXISTS (
                    SELECT 1 FROM worker_status peer
                    WHERE peer.name <> EXCLUDED.name
                      AND least(now(), peer.last_seen)
                          - greatest(EXCLUDED.started_at, peer.started_at)
                          >= %(overlap)s::interval
                ) THEN now() ELSE worker_status.peer_seen_at END
            """,
            {
                "name": WORKER_NAME,
                "egress": hosts.EGRESS_GROUP,
                "started": _PROCESS_STARTED_AT,
                "release": telemetry.RELEASE,
                "tid": held[0] if held else None,
                "tids": held,
                "limit": _task_limit,
                # Reported rather than inferred: the filters live in this host's
                # environment, so nothing else can know what this worker refuses.
                "kinds": WORKER_KINDS,
                "excluded": excluded_kinds(),
                "browser": env.BROWSER_FETCH,
                "capabilities": sorted(capabilities.held()),
                "payload_reads": db.jsonb(payload_reads()),
                "overlap": fleet.OVERLAP_AT_LEAST,
            },
        )
    except Exception:
        logger.exception("worker status report failed")


async def _run_held(task: dict[str, Any], claim: TaskClaim) -> bool:
    return await worker_execution.run_held(
        task, claim, WORKER_NAME, _report_worker_status, HEARTBEAT_SECONDS
    )


async def run_once() -> bool:
    """Claim and run one task; False when the queue had none for this worker."""
    task = _claim_task()
    if not task:
        _report_worker_status()
        return False
    await run_task(task)
    return True


async def run_task(task: dict[str, Any]) -> bool:
    """Runs one claimed task to its end. True when it ended on the host running
    out of memory or threads, which a worker running several tasks backs off
    on; every other ending is the task's own."""
    claim = TaskClaim(task["id"], task["worker"], task["attempts"])
    with _in_flight_lock:
        _in_flight[claim.task_id] = claim
    set_current_claim(claim)
    try:
        return await _run_held(task, claim)
    finally:
        set_current_claim(None)
        with _in_flight_lock:
            _in_flight.pop(claim.task_id, None)


# Kinds that run in a thread of their own, on an event loop of their own,
# beside other tasks when worker_task_slots gives this worker more than one.
# Every other kind runs on the main loop, one at a time, while the threaded
# ones carry on beside it.
#
# A thread, not a coroutine on the shared loop: handlers call the database
# synchronously, so on a shared loop every statement of one task stalls all
# the others (on a worker 103 ms a round trip away, an ingest averaged 38 s and was
# mostly that), and match_mail and a mail backfill never await at all. A loop
# of its own is also why a kind must be audited before it is listed: a module
# global bound to the loop that made it (core.batch.dispatch._batch_client, an
# AsyncOpenAI client) breaks when a second loop uses it.
#
# ingest_source, audited 2026-10-11: no model call and no loop-bound global
# (its fetches are requests and selenium in to_thread, its writes go through
# the thread-safe pool and keep catalog's lock order); host pacing is shared
# process state and is locked (core.fetching.client.pace); hosts.take is one
# UPDATE, so two pulls of one host on one worker get one slot. It is also
# the volume: 8,388 of the 24 hours' tasks to 2026-10-11 01:45 UTC, 3,441
# pending, p50 1 s and p90 17 s but 219 runs over 5 minutes holding the
# worker for 41,000 s between them, most of it waiting on boards.
#
# embed_postings, audited 2026-11-26: no model client or loop-bound
# global (its server calls are requests, one Session per thread, in threads
# of its own), its writes go through the thread-safe pool, and one run holds
# the worker until its backlog is drained (days, for a corpus backfill), which
# on the main loop would keep every other main-loop kind off the embedding
# host for all of it.
#
# judge_page_texts, train_tech_scope, score_tech_scope, train_taste and
# rank_for_you, audited 2026-11-27: no model client or loop-bound global.
# Each handler is its work in one to_thread: judging reads page_fetches and
# shared texts through the thread-safe pool and the shared payload store (as
# embed_postings does from its threads); the two fits read embeddings
# and fit scikit-learn models; scoring is one statement; ranking reads the
# scored pool and folds copies with numpy. On the main loop the fit a
# person's For you page asks for waited behind a whole verify_new run on
# 2026-11-27, with slots free.
#
# collect_payloads, audited 2026-12-09: no model client or loop-bound
# global. It is one to_thread over the thread-safe pool and its own payload
# store, and a run that deletes a backlog holds the worker for as long as the
# deletes take (a thousand a minute or so), which on the main loop would keep
# every other main-loop kind off the host.
#
# compress_payloads, audited 2026-12-09: the same shape, one to_thread over
# the pool and its own store; a run reads, compresses and puts objects for
# up to an hour.
THREADED_KINDS = frozenset(
    {
        "ingest_source",
        "collect_payloads",
        "compress_payloads",
        "embed_postings",
        "judge_page_texts",
        "train_tech_scope",
        "score_tech_scope",
        "train_taste",
        "rank_for_you",
    }
)


class _MainLoop:
    """The one event loop every kind outside THREADED_KINDS runs on, on a
    thread of its own. run() blocks for one coroutine's result, as
    asyncio.Runner.run does, for the one-at-a-time path; submit() hands one
    over without waiting, for the slots.

    One loop for the worker's life: provider clients keep pooled connections
    bound to it, which is why those kinds are not threaded. It is off the
    main thread because a main-loop task there blocked claiming: a worker in
    run_all_filters or fetch_missing_content started no pull until it ended,
    and on 2026-11-22 one worker ran 3 of its 10 slots for whole filter runs
    while 2,300 pulls waited."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="main-loop", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=10)
        self.loop.close()

    def submit(self, coro: Any) -> concurrent.futures.Future[Any]:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def run(self, coro: Any) -> Any:
        return self.submit(coro).result()


class _Slots:
    """Several tasks at once on one worker, under an AIMD limit: it grows by
    one with each task that ends normally, and halves when a task fails on
    the host running out of memory or threads, or when free memory falls under
    worker_memory_reserve_mb. Growth does not judge throughput: the queue
    mixes five-second pulls with half-hour ones and with main-loop kinds, so a
    window's completion rate measured which tasks it drew, and the limit
    walked down to one (two workers at 1 of 4 with 4,000 pulls waiting,
    2026-11-22). A task's weight (worker_task_weights) is the
    slots it takes. Nothing is claimed beyond the limit, nothing but the first
    task is claimed without the reserve free, and a worker holding nothing
    always claims one, so the floor is one task at a time.

    Only the main thread touches this; a task's thread reports its end on
    the queue."""

    def __init__(self, start: int = 1) -> None:
        self.limiter = AdaptiveLimiter(max_c=start, gauge=None)
        self.limiter.limit = start
        self.weights: dict[str, int] = {}
        self.reserve_mb = 0
        # Each running task's id and the slots it takes.
        self.held: dict[int, int] = {}
        # (task id, host exhausted) from whichever thread ran it.
        self.ended: SimpleQueue[tuple[int, bool]] = SimpleQueue()
        self.wake = threading.Event()
        # The task on the main loop, if any; only one runs there at a time.
        self.main_task: int | None = None

    def configure(self, ceiling: int, weights: dict[str, int], reserve_mb: int) -> None:
        self.limiter.max_c = ceiling
        self.limiter.limit = min(self.limiter.limit, ceiling)
        self.weights = weights
        self.reserve_mb = reserve_mb

    def step(self, runner: _MainLoop) -> None:
        """One pass: settle what ended, then claim one task if there is room,
        else wait for a task to end or a poll to pass."""
        global _task_limit
        while not self.ended.empty():
            task_id, exhausted = self.ended.get()
            self.held.pop(task_id, None)
            if task_id == self.main_task:
                self.main_task = None
            self._settle(exhausted)
        free = available_memory_mb()
        short = free is not None and free < self.reserve_mb
        if short and self.held:
            self.limiter.record(rate_limited=True)
        _task_limit = self.limiter.limit
        room = self.limiter.limit - sum(self.held.values())
        task = None
        if not self.held:
            task = _claim_task()
        elif room > 0 and not short:
            skip = [k for k, w in self.weights.items() if w > room]
            if self.main_task is not None:
                skip += [k for k in HANDLERS if k not in THREADED_KINDS]
            task = _claim_task(skip)
        if task is None:
            _report_worker_status()
            self.wake.wait(POLL_SECONDS)
            self.wake.clear()
            return
        self.held[task["id"]] = self.weights.get(task["kind"], 1)
        if task["kind"] not in THREADED_KINDS:
            self.main_task = task["id"]
            runner.submit(run_task(task)).add_done_callback(
                lambda done, task_id=task["id"]: self._main_ended(task_id, done)
            )
            return
        threading.Thread(
            target=self._run, args=(task,), name=f"task-{task['id']}", daemon=True
        ).start()

    def _settle(self, exhausted: bool) -> None:
        if exhausted:
            self.limiter.record(rate_limited=True)
        else:
            self.limiter.limit = min(self.limiter.max_c, self.limiter.limit + 1)

    def _main_ended(self, task_id: int, done: concurrent.futures.Future[Any]) -> None:
        exhausted = False
        try:
            exhausted = bool(done.result())
        except BaseException:
            # As in _run: the claim stays running with its beat stopped, and
            # the reaper requeues it.
            logger.exception(f"Task {task_id} ended abnormally on the main loop")
        self.ended.put((task_id, exhausted))
        self.wake.set()

    def _run(self, task: dict[str, Any]) -> None:
        exhausted = False
        try:
            exhausted = asyncio.run(run_task(task))
        except BaseException:
            # run_task settles every Exception itself; what reaches here is
            # the loop itself failing. The claim stays running with its beat
            # stopped, so the reaper requeues it.
            logger.exception(f"Task {task['id']} thread ended abnormally")
        finally:
            self.ended.put((task["id"], exhausted))
            self.wake.set()


def _task_ceiling() -> int:
    """This worker's ceiling, bounded by its connection pool: each running task
    can hold a connection and its heartbeat another. JOBTRACKER_TASK_SLOTS is
    the host's own value; a worker_task_slots entry for this worker is the
    administrator's override, and the smaller of the two wins, so the admin
    page can lower a host without a deploy but cannot raise it past what the
    host was sized for."""
    named = WORKER_TASK_SLOTS.read().get(WORKER_NAME.lower())
    given = [v for v in (TASK_SLOTS, named) if v is not None]
    return max(1, min(min(given, default=1), pool.MAX_SIZE // 2))


def _refresh_slots(slots: _Slots | None) -> tuple[int, _Slots | None]:
    """Read the ceiling and the slot settings; make the slots the first time
    the ceiling is above one. With JOBTRACKER_TASK_SLOTS set they start at the
    ceiling, and the memory guard halves them from there."""
    ceiling = _task_ceiling()
    if slots is None and ceiling > 1:
        slots = _Slots(ceiling if TASK_SLOTS is not None else 1)
    if slots is not None:
        slots.configure(
            ceiling,
            WORKER_TASK_WEIGHTS.read(),
            WORKER_MEMORY_RESERVE_MB.read(),
        )
    return ceiling, slots


def _seed_gauges() -> None:
    """A gauge is a process value: it read 0 on every worker from each of
    eight restarts on 2026-09-05 until the hourly detector ran, with 19
    alerts open the whole day. The database is the truth; read it once."""
    metrics.refresh_alert_metrics()


def main() -> None:
    global _task_limit
    logging.basicConfig(level=telemetry.log_level())
    telemetry.quiet_request_loggers()
    signal.signal(signal.SIGTERM, _graceful_exit)
    signal.signal(signal.SIGINT, _graceful_exit)
    environment.refuse_unusable(process="worker")
    schema.init_schema()
    payload_stores.claim()
    db.execute(
        "INSERT INTO worker_status (name) VALUES (%s) ON CONFLICT (name) DO UPDATE "
        "SET started_at = now(), current_task_id = NULL, last_seen = now()",
        (WORKER_NAME,),
    )
    metrics.serve()
    _seed_gauges()
    telemetry.init("jobtracker-worker", WORKER_NAME)
    ingest_enabled = os.environ.get("JOBTRACKER_INGEST_SCHEDULER", "1") == "1"
    logger.info(
        f"Worker started (kinds={WORKER_KINDS or 'all'}, "
        f"excluding={excluded_kinds() or 'nothing'}, "
        f"scheduler={'on' if ingest_enabled else 'off'}, "
        f"browser={'on' if env.BROWSER_FETCH else 'off'}, "
        f"secrets: {capabilities.describe()})"
    )
    # A restart is an event: a worker that starts every few minutes is a
    # crash loop, and the release it started on is what a regression is
    # measured against.
    telemetry.capture(
        "worker_started",
        properties={
            "worker": WORKER_NAME,
            "kinds": WORKER_KINDS,
            "excluded_kinds": excluded_kinds(),
            "capabilities": sorted(capabilities.held()),
            "scheduler": ingest_enabled,
        },
    )
    # Provider clients retain pooled connections across tasks. Their loop must
    # live as long as the worker, not be closed after each run_once call.
    runner = _MainLoop()
    try:
        last_housekeeping = 0.0
        ceiling = 1
        slots: _Slots | None = None
        while True:
            if time.monotonic() - last_housekeeping > 60:
                last_housekeeping = time.monotonic()
                try:
                    reap_stale_tasks()
                    reconcile_chunks(CHUNKS_FINISHED)
                    metrics.refresh_queue_gauges()
                    metrics.refresh_alert_metrics()
                    if ingest_enabled:
                        schedule_ingest_cycle()
                except Exception:
                    logger.exception("housekeeping failed")
                try:
                    ceiling, slots = _refresh_slots(slots)
                except Exception:
                    logger.exception("reading task slots failed")
            # One at a time unless JOBTRACKER_TASK_SLOTS or worker_task_slots
            # gives this worker more; switched back, it drains what it holds
            # first.
            if slots is None or (ceiling <= 1 and not slots.held):
                slots, _task_limit = None, None
                if not runner.run(run_once()):
                    time.sleep(POLL_SECONDS)
            else:
                slots.step(runner)
    finally:
        runner.close()


# The container entrypoint is `python -m api.worker`. Without this the module
# imports, defines main(), reaches EOF and exits 0: a clean exit that reads as
# success to every healthcheck, restart policy and metric, while the fleet does
# no work at all. It was dropped once (#142) and went unnoticed until a deploy
# caught up; tests/test_worker_entrypoint.py guards it.
if __name__ == "__main__":
    main()
