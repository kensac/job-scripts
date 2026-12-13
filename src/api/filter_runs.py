"""Whether a person's filter run may start, and starting it.

A run is refused while an overlapping one (the same filter, or a run of all
of the person's filters) is in flight, and when the caller found the person
has no AI access. The user row is locked while checking and enqueueing, so
two requests cannot both start a run. RunDecision is what the run button is
drawn from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from api import db, events, queue
from api.budget import entitlements
from api.task_admission import ACTIVE_STATUSES, InFlight
from api.task_priority import Priority

AdmissionPolicy = Literal["interactive", "scheduled"]


class RunDecision(BaseModel):
    """Whether a run may start now, said to whoever draws the button.

    Declared here beside the decision rather than in the router that shows
    it: `reason` is either why access was refused or IN_PROGRESS, and
    `task_id` is the run already in flight when there is one, otherwise the
    run this decision would start.
    """

    allowed: bool
    reason: str | None
    message: str | None
    task_id: int | None


def conflict(user_id: int, filter_id: int | None, *, policy: AdmissionPolicy) -> InFlight | None:
    # A scheduled splitter may progress while older chunks wait: candidate
    # selection excludes their URLs. Interactive runs wait for the whole run.
    statuses = ("pending", "running") if policy == "scheduled" else ACTIVE_STATUSES
    return db.query_one_as(
        InFlight,
        """
        SELECT id, kind, status, progress, created_at FROM tasks
        WHERE kind IN ('run_filter', 'run_all_filters') AND status = ANY(%(statuses)s)
          AND (payload->>'user_id')::bigint = %(uid)s
          AND (%(fid)s::bigint IS NULL OR kind = 'run_all_filters'
               OR (payload->>'filter_id')::bigint = %(fid)s)
        ORDER BY id DESC LIMIT 1
        """,
        {"uid": user_id, "fid": filter_id, "statuses": list(statuses)},
    )


@dataclass(frozen=True)
class RunAdmission:
    task_id: int | None
    conflict: InFlight | None = None
    access_failure: entitlements.AIAccessError | None = None

    def decision(self) -> RunDecision:
        if self.access_failure:
            return RunDecision(
                allowed=False,
                reason=self.access_failure.reason,
                message=self.access_failure.message,
                task_id=None,
            )
        return RunDecision(
            allowed=self.conflict is None,
            reason="IN_PROGRESS" if self.conflict else None,
            message="An overlapping filter run is already in progress." if self.conflict else None,
            task_id=self.conflict.id if self.conflict else self.task_id,
        )


def admission(
    user_id: int, filter_id: int | None, *, access_failure: entitlements.AIAccessError | None
) -> RunAdmission:
    if access_failure:
        return RunAdmission(None, access_failure=access_failure)
    return RunAdmission(None, conflict(user_id, filter_id, policy="interactive"))


def enqueue(
    user_id: int,
    filter_id: int | None,
    *,
    policy: AdmissionPolicy,
    dedupe_key: str | None = None,
) -> RunAdmission:
    payload: dict[str, object] = {"user_id": user_id}
    if filter_id is not None:
        payload["filter_id"] = filter_id
    if policy == "scheduled":
        payload["batched"] = True
        payload["scheduled"] = True
    with db.transaction():
        # A user row exists even when no task does. Locking it makes checking
        # and enqueueing serial across API processes and scheduling workers.
        db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
        blocked = conflict(user_id, filter_id, policy=policy)
        if blocked:
            return RunAdmission(None, blocked)
        # A person who pressed run waits on it, and on its chunks, which
        # queue.insert claims at least as soon as their parent.
        task_id = queue.insert(
            "run_all_filters" if filter_id is None else "run_filter",
            payload,
            dedupe_key,
            priority=Priority.INTERACTIVE if policy == "interactive" else Priority.BACKGROUND,
        )
    if task_id is not None:
        events.publish_task(task_id)
    return RunAdmission(task_id)
