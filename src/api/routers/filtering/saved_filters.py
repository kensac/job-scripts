"""A person's filter list, and the routes that write it (api.filters.saved)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, task_admission
from api.auth import require_user
from api.budget import entitlements
from api.filters import runs, saved
from api.identity import AuthedUser
from api.models import FilterCreate, FilterPatch, Ok

router = APIRouter()


class FilterRow(saved.Filter):
    """A filter as the list shows it: the run in flight for this one, and
    whether another may start."""

    task: task_admission.InFlight | None
    run_admission: runs.RunDecision


class FilterList(BaseModel):
    filters: list[FilterRow]
    run_all_task: task_admission.InFlight | None
    run_all_admission: runs.RunDecision
    # Whether this person may START a run, which is a different question from
    # whether one may start NOW. `run_all_admission` answers the second: it
    # carries the budget reason, and the id of a run already in flight so the
    # page can show its progress. Folding permission into it would throw that
    # id away for exactly the people who cannot start one, who still have the
    # hourly sweep running on their behalf and still want to watch it.
    may_run_by_hand: bool
    may_run_message: str | None


@router.get("/user/filters")
def list_filters(user: AuthedUser = Depends(require_user)) -> FilterList:
    """Each filter carries its in-flight run, and the list carries the
    in-flight run-all, so a button is disabled from server state."""
    rows = db.query_as(
        saved.Filter,
        f"SELECT {saved.FILTER_COLS} FROM user_filters WHERE user_id = %s ORDER BY id",
        (user.id,),
    )
    access_failure = entitlements.access_failure(user)
    may_run = runs.may_run_by_hand(user)
    return FilterList(
        filters=[
            FilterRow(
                **row.model_dump(),
                task=runs.in_flight(user.id, "run_filter", row.id),
                run_admission=runs.admission(
                    user.id, row.id, access_failure=access_failure
                ).decision(),
            )
            for row in rows
        ],
        run_all_task=runs.in_flight(user.id, "run_all_filters"),
        run_all_admission=runs.admission(user.id, None, access_failure=access_failure).decision(),
        may_run_by_hand=may_run,
        may_run_message=None if may_run else runs.NOT_PERMITTED_MESSAGE,
    )


@router.post("/user/filters")
def create_filter(
    body: FilterCreate, user: AuthedUser = Depends(require_user)
) -> saved.SavedFilter:
    return saved.create(user, body)


@router.patch("/user/filters/{filter_id}")
def patch_filter(
    filter_id: int, body: FilterPatch, user: AuthedUser = Depends(require_user)
) -> saved.SavedFilter:
    return saved.update(user, filter_id, body)


@router.delete("/user/filters/{filter_id}")
def delete_filter(filter_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    saved.delete(user, filter_id)
    return Ok()
