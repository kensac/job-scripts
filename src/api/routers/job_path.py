"""Why one posting is or is not on this person's board, stage by stage."""

from fastapi import APIRouter, Depends

from api.auth import require_user
from api.board.access import require_visible_job
from api.identity import AuthedUser
from api.posting_path import assembly as path_assembly
from api.posting_path.models import PostingPath
from api.problem import refuse

router = APIRouter()


@router.get("/user/jobs/{job_id}/path")
def own_posting_path(job_id: int, user: AuthedUser = Depends(require_user)) -> PostingPath:
    require_visible_job(user, job_id, "j.id")
    path = path_assembly.for_user(job_id, user.id)
    if path is None:
        raise refuse(404, "NOT_FOUND", "unknown job")
    return path
