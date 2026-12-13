"""Whether a person's filter run may start, and starting it.

A run is refused while an overlapping one (the same filter, or a run of all
of the person's filters) is in flight, and when the caller found the person
has no AI access. The user row is locked while checking and enqueueing, so
two requests cannot both start a run. RunDecision is what the run button is
drawn from.

Who may start a run by hand, and whether saving a filter starts one, are
decided here too, so a route and a save ask the same question.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from api import db, events, queue
from api.budget import entitlements
from api.config import group_access_allowed
from api.config_keys.boards import FILTER_REJUDGE_ON_CHANGE_GROUPS, FILTER_RUN_GROUPS
from api.identity import AuthedUser, administers
from api.problem import refuse
from api.task_admission import ACTIVE_STATUSES, InFlight
from api.task_priority import Priority

AdmissionPolicy = Literal["interactive", "scheduled"]

# Why a run a person asked for did not start: their AI access was refused, or
# the hourly sweep will judge the board instead (DEFERRED).
Blocked = entitlements.AccessReason | Literal["DEFERRED"]

NOT_PERMITTED_MESSAGE = (
    "Starting a run by hand is limited to admins. Your board is still re-judged "
    "by the hourly sweep, at batch price, and fills in as verdicts land."
)
DEFERRED_MESSAGE = (
    "The board is re-judged under the new prompt at the next hourly sweep, at batch price, "
    "and fills back in as verdicts land. Press Run to re-evaluate now."
)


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


def rejudge_on_change(user: AuthedUser) -> bool:
    return group_access_allowed(FILTER_REJUDGE_ON_CHANGE_GROUPS, user.groups)


def may_run_by_hand(user: AuthedUser) -> bool:
    """Whether this person may start a run themselves.

    A run re-judges every posting in the catalog against a prompt. It is the
    most expensive thing a button in this product can do: three filter edits on
    one account cost 10.27 dollars in a day on 2026-09-08, which is what closed
    `filter_rejudge_on_change_groups`. That closed the automatic path and left
    the manual one open, so this closes the other half.

    Deliberately NOT folded into `admission`. That answers whether a run may
    start now, and carries the budget reason and the id of a run already in
    flight; overwriting it with a permission refusal would throw that id away
    for exactly the people who cannot start one, who still have the hourly
    sweep running for them and still want to watch it.
    """
    return administers(user) or group_access_allowed(FILTER_RUN_GROUPS, user.groups)


def in_flight(user_id: int, kind: str, filter_id: int | None = None) -> InFlight | None:
    """The run of this kind still in flight for this person (for one filter
    when given), if any. A parent that split into chunks is 'waiting', not
    'running', and is still in flight.

    `kind` is selected because the shape a task in flight has is declared
    once, beside `task_admission.in_flight`, rather than copied per query."""
    return db.query_one_as(
        InFlight,
        """
        SELECT id, kind, status, progress, created_at FROM tasks
        WHERE kind = %(kind)s
          AND status IN ('pending', 'running', 'awaiting_batch', 'waiting')
          AND (payload->>'user_id')::bigint = %(uid)s
          AND (%(fid)s::bigint IS NULL OR (payload->>'filter_id')::bigint = %(fid)s)
        ORDER BY id DESC LIMIT 1
        """,
        {"kind": kind, "uid": user_id, "fid": filter_id},
    )


def _refuse_second_run(running: InFlight | None) -> None:
    """A second run while the first is in flight is refused, not queued: the
    page disabled its button only while it remembered its own task id, so a
    reload could queue the same run twice while the first parked on the
    provider's batch."""
    if running:
        raise refuse(409, "IN_PROGRESS", "this run is already in progress", task_id=running.id)


def start(
    user: AuthedUser, filter_id: int | None, *, defer_conflict: bool = False
) -> tuple[int | None, Blocked | None]:
    """Start a run the person asked for: of one filter, or of all of theirs
    when `filter_id` is None. A run already in flight refuses it with 409
    IN_PROGRESS, or, with `defer_conflict`, leaves it to the sweep."""
    decision = admission(user.id, filter_id, access_failure=entitlements.access_failure(user))
    if decision.access_failure:
        return None, decision.access_failure.reason
    result = decision if decision.conflict else enqueue(user.id, filter_id, policy="interactive")
    if result.conflict:
        if defer_conflict:
            return None, "DEFERRED"
        _refuse_second_run(result.conflict)
    return result.task_id, None


def start_on_change(user: AuthedUser, filter_id: int) -> tuple[int | None, Blocked | None]:
    """A save that would run the filter: runs it when the person's group
    re-judges on change, otherwise says the sweep will (the maintainer,
    2026-09-09: stop recomputing whenever a filter changes, behind a flag)."""
    if not rejudge_on_change(user):
        return None, "DEFERRED"
    return start(user, filter_id, defer_conflict=True)


def blocked_message(user: AuthedUser, blocked: Blocked) -> str:
    if blocked == "DEFERRED":
        return DEFERRED_MESSAGE
    # The refusal itself, when it still stands, carries what the reason
    # alone cannot: the model a NO_PRICE refusal is about.
    failure = entitlements.access_failure(user)
    if failure is not None and failure.reason == blocked:
        return failure.message
    return entitlements.access_message(blocked, entitlements.get_entitlement(user))
