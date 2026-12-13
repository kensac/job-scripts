"""Configuration for sponsor-owned boards that are not personal boards.

Every write is api.managed_boards'; the list read is this page's own.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, managed_boards
from api.config_keys.access import PUBLIC_JOB_LISTS_ENABLED
from api.identity import AuthedUser
from api.managed_boards import ManagedBoard, ManagedBoardCreate, ManagedBoardPatch
from api.problem import refuse
from api.routers.admin.shared import require_admin

router = APIRouter()


class ManagedBoards(BaseModel):
    boards: list[ManagedBoard]


class ListedManagedBoard(ManagedBoard):
    """A board as the list shows it: what an administrator scans the boards
    for. `jobs_on_board` is the current projection, the rows a visitor sees
    when the board is published. `open_feedback` counts visitors' notes about
    the board nobody has answered. `week_cost_usd` is the recorded model spend
    of its runs over the last seven days, and `latest_run` its newest run,
    null when it has never run."""

    jobs_on_board: int
    open_feedback: int
    week_cost_usd: float
    latest_run: managed_boards.ManagedBoardRun | None


class ListedManagedBoards(BaseModel):
    """`public_lists_enabled` is the instance's `public_job_lists_enabled`:
    while it is off, a published board runs and keeps its projection, but
    nobody outside reads it."""

    boards: list[ListedManagedBoard]
    public_lists_enabled: bool


class ManagedBoardLatestRun(BaseModel):
    run: managed_boards.ManagedBoardRun | None


_LISTED_COLS = (
    f"{managed_boards.BOARD_COLUMNS}, "
    "(SELECT count(*) FROM managed_board_jobs j WHERE j.managed_board_id = b.id) "
    "AS jobs_on_board, "
    "(SELECT count(*) FROM job_list_feedback f "
    "WHERE f.managed_board_id = b.id AND f.status = 'open') AS open_feedback, "
    "COALESCE((SELECT sum(c.cost_usd) FROM model_calls c WHERE c.managed_board_id = b.id "
    "AND c.created_at >= now() - interval '7 days'), 0)::float8 AS week_cost_usd"
)


@router.get("/managed-boards")
def list_managed_boards(user: AuthedUser = Depends(require_admin)) -> ListedManagedBoards:
    rows = db.query(f"SELECT {_LISTED_COLS} FROM managed_boards b ORDER BY b.slug")
    return ListedManagedBoards(
        boards=[
            ListedManagedBoard(**row, latest_run=managed_boards.latest(row["id"])) for row in rows
        ],
        public_lists_enabled=PUBLIC_JOB_LISTS_ENABLED.read(),
    )


@router.post("/managed-boards/bootstrap")
def bootstrap_managed_boards(
    user: AuthedUser = Depends(require_admin),
) -> ManagedBoards:
    """Create the versioned starter boards as drafts for this sponsor. A board
    is found by its slug: one that exists is returned as it is when it is still
    the untouched draft, and refused as drift otherwise, never rewritten."""
    return ManagedBoards(boards=managed_boards.bootstrap(user.id))


@router.get("/managed-boards/{board_id}")
def get_managed_board(board_id: int, user: AuthedUser = Depends(require_admin)) -> ManagedBoard:
    return managed_boards.require(board_id)


@router.post("/managed-boards/{board_id}/run")
def run_managed_board(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> managed_boards.ManagedBoardRunQueued:
    try:
        return managed_boards.admit(board_id)
    except managed_boards.RunRefusal as exc:
        status = {"NOT_FOUND": 404, "STORAGE_UNAVAILABLE": 503}.get(exc.code, 409)
        raise refuse(status, exc.code, exc.message, task_id=exc.task_id) from exc


@router.get("/managed-boards/{board_id}/runs/latest")
def latest_managed_board_run(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> ManagedBoardLatestRun:
    managed_boards.require(board_id)
    return ManagedBoardLatestRun(run=managed_boards.latest(board_id))


@router.get("/managed-boards/{board_id}/cost")
def managed_board_cost(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> managed_boards.ManagedBoardCost:
    managed_boards.require(board_id)
    return managed_boards.cost(board_id)


@router.post("/managed-boards")
def create_managed_board(
    body: ManagedBoardCreate, user: AuthedUser = Depends(require_admin)
) -> ManagedBoard:
    return managed_boards.create(body, body.sponsor_user_id or user.id)


@router.patch("/managed-boards/{board_id}")
def patch_managed_board(
    board_id: int, body: ManagedBoardPatch, user: AuthedUser = Depends(require_admin)
) -> ManagedBoard:
    return managed_boards.edit(board_id, body)
