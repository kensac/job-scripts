"""Starting a person's filter runs by hand (api.filters.runs)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db
from api.auth import require_user
from api.filters import runs
from api.identity import AuthedUser
from api.problem import refuse

router = APIRouter()


class RunQueued(BaseModel):
    task_id: int | None


def _refuse_unpermitted_run(user: AuthedUser) -> None:
    if not runs.may_run_by_hand(user):
        raise refuse(403, "NOT_PERMITTED", runs.NOT_PERMITTED_MESSAGE)


@router.post("/user/filters/{filter_id}/run")
def run_filter(filter_id: int, user: AuthedUser = Depends(require_user)) -> RunQueued:
    _refuse_unpermitted_run(user)
    if not db.query_one(
        "SELECT id FROM user_filters WHERE id = %s AND user_id = %s", (filter_id, user.id)
    ):
        raise refuse(404, "NOT_FOUND", "unknown filter")
    task_id, blocked = runs.start(user, filter_id)
    if blocked:
        raise refuse(402, blocked, runs.blocked_message(user, blocked))
    return RunQueued(task_id=task_id)


@router.post("/user/filters/run-all")
def run_all_filters(user: AuthedUser = Depends(require_user)) -> RunQueued:
    _refuse_unpermitted_run(user)
    task_id, blocked = runs.start(user, None)
    if blocked:
        raise refuse(402, blocked, runs.blocked_message(user, blocked))
    return RunQueued(task_id=task_id)
