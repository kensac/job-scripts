"""The live feeds as server-sent events (api.live_events has the contract).

Each route answers one feed, the caller's own or the admin one, so a page
never receives an event it was not entitled to read; which feed a stream is
on is decided here, from the authenticated caller, never from the request.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response

from api import live_events
from api.auth import AuthedUser, require_user
from api.problem import ProblemResponse, refuse
from api.routers.admin import require_admin

router = APIRouter()

_STREAM: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/event-stream": {}}},
    429: {"model": ProblemResponse},
}


def _open(
    scope: str, user: AuthedUser, last_event_id: str | None
) -> live_events.EventStreamResponse:
    try:
        stream, first = live_events.HUB.open(scope, last_event_id, user.id)
    except live_events.TooManyStreams:
        raise refuse(
            429,
            "TOO_MANY_STREAMS",
            "too many live streams open; close some tabs",
            # Long enough for a closed tab's stream to be gone.
            headers={"Retry-After": "30"},
        ) from None
    return live_events.EventStreamResponse(live_events.HUB, stream, first)


@router.get(
    "/events",
    response_class=Response,
    responses=_STREAM,
)
async def own_events(
    user: AuthedUser = Depends(require_user),
    last_event_id: str | None = Header(default=None),
) -> Response:
    """The caller's own tasks and board rows, as they change."""
    return _open(live_events.user_scope(user.id), user, last_event_id)


@router.get(
    "/admin/events",
    response_class=Response,
    responses=_STREAM,
)
async def admin_events(
    admin: AuthedUser = Depends(require_admin),
    last_event_id: str | None = Header(default=None),
) -> Response:
    """Every task's state, as it changes."""
    return _open(live_events.ADMIN, admin, last_event_id)
