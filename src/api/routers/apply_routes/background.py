"""A person's background write-ups: listed as a connection, written whole."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api.apply import background
from api.auth import require_user
from api.connections import MAX_FIRST, PageInfo, cursor_for, decode_cursor
from api.identity import AuthedUser
from api.models import Ok
from api.problem import refuse

router = APIRouter()

# A cursor names the person's list; their entries are ordered by id.
_QUERY = {"list": "background"}


class BackgroundConnection(BaseModel):
    nodes: list[background.BackgroundEntry]
    page_info: PageInfo
    total_count: int


@router.get("/user/background")
def list_background(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_user),
) -> BackgroundConnection:
    """The person's write-ups in the order they added them, as a connection
    (api.connections). Every one goes to every draft."""
    position = decode_cursor(after, _QUERY) if after else None
    if position is not None and (not isinstance(position, int) or isinstance(position, bool)):
        raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
    nodes, more, total = background.page(user.id, first, position)
    return BackgroundConnection(
        nodes=nodes,
        page_info=PageInfo(
            end_cursor=cursor_for(_QUERY, nodes[-1].id) if nodes else None,
            has_next_page=more,
        ),
        total_count=total,
    )


def _title_taken() -> Exception:
    return refuse(409, "TITLE_TAKEN", "another write-up already has this title")


@router.post("/user/background", status_code=201)
def create_background(
    body: background.BackgroundEntryIn, user: AuthedUser = Depends(require_user)
) -> background.BackgroundEntry:
    entry = background.create(user.id, body)
    if entry is None:
        raise _title_taken()
    return entry


@router.put("/user/background/{entry_id}")
def replace_background(
    entry_id: int, body: background.BackgroundEntryIn, user: AuthedUser = Depends(require_user)
) -> background.BackgroundEntry:
    """The whole entry, replaced."""
    try:
        entry = background.replace(user.id, entry_id, body)
    except background.TitleTaken as exc:
        raise _title_taken() from exc
    if entry is None:
        raise refuse(404, "NOT_FOUND", "unknown write-up")
    return entry


@router.delete("/user/background/{entry_id}")
def delete_background(entry_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    if not background.delete(user.id, entry_id):
        raise refuse(404, "NOT_FOUND", "unknown write-up")
    return Ok()
