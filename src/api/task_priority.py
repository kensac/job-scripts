"""Whether a person is waiting on a task, which is how soon it is claimed.

The claim takes tasks in the order they became due
(api.worker_lifecycle.claims.CLAIM_ORDER). That order is fair to bulk work
and blind to people. Over the 30 days to 2026-12-13 a board recompute a
person asked for by changing their sources or filters waited p50 15 s, p95
313 s and at most 908 s to be claimed, and every one of the 50 that waited
over 30 s had older work claimed ahead of it: the hourly pulls still queued
from the cycle before, 824 of them in the worst case.

So whoever enqueues a task says who is waiting on it (api.queue.enqueue,
api.task_admission), the tasks table keeps it in `priority`, and the claim
counts each level as due HEAD_START earlier. Bulk work is not starved by
it: a task due at T is passed only by waited-on tasks due before
T + HEAD_START, so however long a stream of requests runs, it delays a
sweep by at most that long.

A kind does not have a priority of its own: a board recompute is a person's
request after an edit and a sweep's every cycle. The caller knows which.
"""

from __future__ import annotations

from enum import IntEnum
from typing import LiteralString


class Priority(IntEnum):
    """Who is waiting on a task. Stored in tasks.priority."""

    BACKGROUND = 0
    """Nobody: a schedule, a sweep, a catch-up, or the fan-out of one."""

    INTERACTIVE = 1
    """A person asked for it and is waiting to see the result."""


# How much earlier a task counts as due for each level of priority. Longer
# than the queue's backlog runs, so a request is not left behind pulls that
# are themselves late: scheduled pulls waited p95 2.8 hours over the same 30
# days, so the work ahead of a request can be that old.
HEAD_START: LiteralString = "interval '1 day'"

# The term the claim subtracts from when a task became due.
CLAIM_HEAD_START: LiteralString = f"tasks.priority * {HEAD_START}"
