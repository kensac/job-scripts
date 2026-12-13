"""How a worker stops: it takes nothing new, lets what it holds finish within
a window, and gives back only what does not.

A stop signal (a deploy recreating the container) closes the claim gate at
once. The tasks the worker holds run on, their heartbeats with them, so the
reaper leaves them alone, until each has ended or the window closes; then
every task still held is released to pending with its attempt given back,
and the process exits. A second signal releases at once.

The window ends early when nothing left is likely to finish in it: waiting
then would only hold the host's free slots idle for a release that comes
anyway. Each held task is judged once, when the drain starts, against its
kind's recent runs (`likely_to_finish`).

A released task is not stopped, only handed back, so the process exits
straight after the release: a handler left running could write beside the
worker that claims the task next. That is why no task is released early on
its own while others are still finishing.
"""

from __future__ import annotations

import contextlib
import datetime
import itertools
import logging
import os
import threading
import time
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from typing import Literal

from api import db, task_history, telemetry
from tasks.runtime import TaskClaim

logger = logging.getLogger(__name__)

# How long a stopping worker lets the tasks it holds run on, in seconds. A
# fact about the host's container, not an app_config row: whatever stops the
# container kills the process once its own stop timeout passes (compose's
# stop_grace_period, ten seconds unless set), and a worker killed while
# draining releases nothing, so every task it held waits out the reaper's
# heartbeat window instead. The two are set together, the stop timeout longer
# by the time a release takes, and the default of none keeps a container with
# no stop timeout set releasing at once.
WINDOW_SECONDS = float(os.environ.get("JOBTRACKER_DRAIN_SECONDS", "0"))

# How long the worker may outlive its last task. A deploy waits on it.
_POLL_SECONDS = 0.5

# The kind's runs that ended in the last week inform the estimate: enough of
# the long ones it decides (289 ingest pulls over ten minutes in the 7 days to
# 2026-12-13) while still describing the boards the fleet pulls today.
_HISTORY_DAYS = 7

# Fewer runs that outlasted the task than this and the share is noise (its
# standard error at one half is 0.11 at 20), so the task is given the window.
_FEWEST_RUNS = 20

type ReleaseReason = Literal["window_closed", "would_not_finish", "second_signal"]
"""Why a stopping worker gave a task back, recorded on its `released` step."""


@dataclass(frozen=True)
class Held:
    """A task this worker holds: its claim, its kind, and when it was claimed
    (`time.monotonic()`)."""

    claim: TaskClaim
    kind: str
    since: float


# Kept as named constants so the tests that pin these statements run them:
# the drain ends in os._exit().
RELEASE_SQL = task_history.recorded(
    "UPDATE tasks SET status = 'pending', attempts = GREATEST(attempts - 1, 0), "
    "started_at = NULL, last_heartbeat = NULL "
    "WHERE id = %s AND status = 'running' AND worker = %s AND attempts = %s "
    "RETURNING id, worker, attempts, %s::text AS reason",
    "released",
    detail=("reason",),
)
"""Hand a held task back unspent. Guarded by the claim: a deploy is exactly
when a worker is most likely to have lost a task to the reaper already, and
requeueing then would hand back a run another worker is midway through."""

DRAINING_SQL = task_history.recorded(
    "UPDATE tasks SET last_heartbeat = now() "
    "WHERE id = %s AND status = 'running' AND worker = %s AND attempts = %s "
    "RETURNING id, worker, attempts, %s::timestamptz AS until, %s::boolean AS likely",
    "draining",
    detail=("until", "likely"),
)
"""Record that a held task is running out the window, under its claim, so a
task that ended a moment before is not recorded as draining after its end."""


def likely_to_finish(kind: str, elapsed: float, within: float) -> bool | None:
    """Whether a `kind` task `elapsed` seconds into its run is more likely
    than not to end within `within` seconds more. Judged by the kind's runs
    that ended in the last week having lasted longer than `elapsed`: the share
    of them that ended by `elapsed + within`. None when too few did to say.

    Elapsed time is what decides it. Pull times are heavy-tailed, so the
    longer a pull has run the less likely it is to end soon: of the 30 days'
    ingest pulls to 2026-12-13, 93% of those past 30 s ended within five more
    minutes, 43% of those past ten minutes, and 17% past half an hour."""
    row = db.query_one(
        """
        SELECT count(*) AS outlasted,
               count(*) FILTER (
                   WHERE finished_at - started_at <= make_interval(secs => %(by)s)) AS ended
        FROM tasks
        WHERE kind = %(kind)s AND status IN ('done', 'failed')
          AND finished_at > now() - make_interval(days => %(days)s)
          AND finished_at - started_at > make_interval(secs => %(elapsed)s)
        """,
        {"kind": kind, "elapsed": elapsed, "by": elapsed + within, "days": _HISTORY_DAYS},
    )
    if row is None or row["outlasted"] < _FEWEST_RUNS:
        return None
    return row["ended"] * 2 > row["outlasted"]


class Drain:
    """One worker's stop: `start` once, `request` from its signal handler,
    `claiming` around each claim.

    `held` returns the tasks the worker holds now; a task leaves it when its
    run has settled the row. `end_process` ends the process (os._exit, so no
    handler thread can hold it open)."""

    def __init__(
        self,
        worker: str,
        window: float,
        held: Callable[[], Collection[Held]],
        end_process: Callable[[int], object] = os._exit,
    ) -> None:
        self.worker = worker
        self.window = window
        self._held = held
        self._end_process = end_process
        self._gate = threading.Lock()
        self._stopping = threading.Event()
        self._cut_short = threading.Event()
        self._signals = itertools.count()

    @contextlib.contextmanager
    def claiming(self) -> Iterator[bool]:
        """Held around a claim and the recording of what it took. Yields
        whether the worker may claim: False once a stop is requested. The
        drain waits for a claim already inside to finish, so it sees every
        task the worker took."""
        with self._gate:
            yield not self._stopping.is_set()

    def start(self) -> None:
        """Start the thread that drains the worker once a stop is requested.
        Started ahead, because starting a thread takes a lock the main thread
        may be holding when a signal interrupts it."""
        threading.Thread(target=self._run, name="drain", daemon=True).start()

    def request(self) -> None:
        """A stop signal: the first starts the drain, any later one cuts it
        short. Safe in a signal handler: it only sets events the drain
        thread waits on, and `next` on the counter is one step, so a signal
        landing inside this call cannot count as the first twice."""
        if next(self._signals):
            self._cut_short.set()
        else:
            self._stopping.set()

    def _run(self) -> None:
        self._stopping.wait()
        began = time.monotonic()
        deadline = began + self.window
        with self._gate:
            pass  # a claim already in progress has recorded what it took
        held = list(self._held())
        logger.info(f"Stopping: {len(held)} tasks held, up to {self.window:g}s to finish")
        likely = self._judge(held, deadline)
        reason = self._wait(likely, deadline)
        released = self._release(reason) if reason else 0
        logger.info(
            f"Stopped after {time.monotonic() - began:.1f}s: released {released} of the "
            f"{len(held)} tasks held ({reason or 'every one ended'})"
        )
        # Read with worker_started: how often a roll still throws work away.
        telemetry.capture(
            "worker_drained",
            properties={
                "worker": self.worker,
                "window_seconds": self.window,
                "held": len(held),
                "released": released,
                "reason": reason,
                "seconds": round(time.monotonic() - began, 1),
            },
        )
        telemetry.shutdown()
        self._end_process(0)

    def _judge(self, held: list[Held], deadline: float) -> dict[int, bool | None]:
        """Each held task's chance of ending before the deadline, recorded
        as its `draining` step. None where the kind's history cannot say,
        and for every task once the deadline has passed."""
        judged: dict[int, bool | None] = {}
        until = datetime.datetime.now(datetime.UTC) + datetime.timedelta(
            seconds=deadline - time.monotonic()
        )
        for task in held:
            now = time.monotonic()
            if now >= deadline:
                break
            claim = task.claim
            try:
                judged[claim.task_id] = likely_to_finish(
                    task.kind, now - task.since, deadline - now
                )
                db.execute(
                    DRAINING_SQL,
                    (claim.task_id, claim.worker, claim.attempts, until, judged[claim.task_id]),
                )
            except Exception:
                # Unjudged, the task is given the window: the most a failed
                # estimate costs is the wait.
                logger.warning(f"Task {claim.task_id}: drain estimate failed", exc_info=True)
        return judged

    def _wait(self, likely: dict[int, bool | None], deadline: float) -> ReleaseReason | None:
        """Wait while a held task may still end here. None when none is left
        to release."""
        while True:
            held = self._held()
            if not held:
                return None
            if all(likely.get(t.claim.task_id) is False for t in held):
                return "would_not_finish"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "window_closed"
            if self._cut_short.wait(min(remaining, _POLL_SECONDS)):
                return "second_signal"

    def _release(self, reason: ReleaseReason) -> int:
        """Release every task still held. One failure leaves that task to the
        reaper and does not stop the others."""
        released = 0
        for task in self._held():
            claim = task.claim
            try:
                released += db.execute_count(
                    RELEASE_SQL, (claim.task_id, claim.worker, claim.attempts, reason)
                )
            except Exception:
                logger.exception(f"Task {claim.task_id}: release failed, left to the reaper")
        return released
