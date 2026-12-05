"""The live feeds as server-sent events (api.live_events has the contract).

Each route answers one feed, the caller's own or the admin one, so a page
never receives an event it was not entitled to read; which feed a stream is
on is decided here, from the authenticated caller, never from the request.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header

from api import live_events
from api.auth import AuthedUser, require_user
from api.routers.admin import require_admin

router = APIRouter()

_STREAM: dict[int | str, dict[str, Any]] = {200: {"content": {"text/event-stream": {}}}}


def _open(scope: str, last_event_id: str | None) -> live_events.EventStreamResponse:
    stream, first = live_events.HUB.open(scope, last_event_id)
    return live_events.EventStreamResponse(live_events.HUB, stream, first)


@router.get(
    "/events",
    response_class=live_events.EventStreamResponse,
    status_code=200,
    responses=_STREAM,
)
async def own_events(
    user: AuthedUser = Depends(require_user),
    last_event_id: str | None = Header(default=None),
) -> live_events.EventStreamResponse:
    """The caller's own tasks and board rows, as they change."""
    return _open(live_events.user_scope(user.id), last_event_id)


@router.get(
    "/admin/events",
    response_class=live_events.EventStreamResponse,
    status_code=200,
    responses=_STREAM,
)
async def admin_events(
    _admin: AuthedUser = Depends(require_admin),
    last_event_id: str | None = Header(default=None),
) -> live_events.EventStreamResponse:
    """Every task's state, as it changes."""
    return _open(live_events.ADMIN, last_event_id)
