"""The live feeds as server-sent events (api.live_events has the contract).

Each route answers one feed, the caller's own or the admin one, so a page
never receives an event it was not entitled to read; which feed a stream is
on is decided here, from the authenticated caller or the ticket it was
granted, never from the request.

Two ways in:
- /v1/events and /v1/admin/events, for a page on this instance's origin,
  authenticated like any request;
- /v1/stream?ticket=..., for a page on another origin, with a ticket its
  server minted at /v1/stream/tickets (api.stream_tickets). Only this path
  answers cross-origin, to the origins in JOBTRACKER_STREAM_ORIGINS, and
  without credentials: the ticket is the credential.
"""

from __future__ import annotations

import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response
from pydantic import BaseModel

from api import live_events, stream_tickets
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import ProblemResponse, refuse
from api.routers.admin.shared import require_admin
from core.env import env_list

router = APIRouter()

_STREAM: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/event-stream": {}}},
    429: {"model": ProblemResponse},
}

# The origins whose pages may read /v1/stream, as `scheme://host[:port]`.
# Empty by default: no other site's page reads a feed unless the owner says.
STREAM_ORIGINS = frozenset(
    origin.lower().rstrip("/") for origin in env_list("JOBTRACKER_STREAM_ORIGINS")
)


def _open(
    scope: str, holder: int, last_event_id: str | None, headers: dict[str, str] | None = None
) -> live_events.EventStreamResponse:
    """The stream, or the refusal past STREAMS_PER_PERSON. `headers` go on
    either answer."""
    try:
        stream, first = live_events.HUB.open(scope, last_event_id, holder)
    except live_events.TooManyStreams:
        raise refuse(
            429,
            "TOO_MANY_STREAMS",
            "too many live streams open; close some tabs",
            # Long enough for a closed tab's stream to be gone.
            headers={"Retry-After": "30", **(headers or {})},
        ) from None
    response = live_events.EventStreamResponse(live_events.HUB, stream, first)
    response.headers.update(headers or {})
    return response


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
    return _open(live_events.user_scope(user.id), user.id, last_event_id)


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
    return _open(live_events.ADMIN, admin.id, last_event_id)


class StreamTicketRequest(BaseModel):
    feed: Literal["own", "admin"]


class StreamTicket(BaseModel):
    ticket: str
    expires_in: int
    expires_at: datetime.datetime


@router.post("/stream/tickets", status_code=201, response_model=StreamTicket)
def mint_stream_ticket(
    body: StreamTicketRequest, user: AuthedUser = Depends(require_user)
) -> StreamTicket:
    """A ticket that opens one feed at /v1/stream for the next minute. The
    admin feed's needs the caller to administer, as /v1/admin/events does."""
    if body.feed == "admin":
        require_admin(user)
    ticket, expires_at = stream_tickets.mint(user.id, body.feed, admin=body.feed == "admin")
    return StreamTicket(
        ticket=ticket, expires_in=stream_tickets.LIFETIME_SECONDS, expires_at=expires_at
    )


def _cors(origin: str | None) -> dict[str, str]:
    """The CORS headers for a /v1/stream response: the origin echoed when it
    is allowed, nothing else. Vary on Origin either way, so a cache never
    hands one origin's answer to another."""
    headers = {"Vary": "Origin"}
    if origin and origin.lower().rstrip("/") in STREAM_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
    return headers


@router.get(
    "/stream",
    response_class=Response,
    responses={**_STREAM, 401: {"model": ProblemResponse}},
)
async def ticket_stream(
    ticket: str = Query(),
    last_event_id: str | None = Query(
        default=None,
        description="As the Last-Event-ID header, for a client that opens a new "
        "connection (a new ticket) rather than letting EventSource reconnect.",
    ),
    last_event_id_header: str | None = Header(default=None, alias="last-event-id"),
    origin: str | None = Header(default=None),
) -> Response:
    """The feed a ticket from /v1/stream/tickets grants, readable from the
    origins in JOBTRACKER_STREAM_ORIGINS."""
    cors = _cors(origin)
    granted = stream_tickets.redeem(ticket)
    if granted is None:
        raise refuse(
            401, "TICKET_INVALID", "the stream ticket is not valid or has expired", headers=cors
        )
    if granted.feed == "admin" and not granted.admin:
        raise refuse(403, "FORBIDDEN", "admin group required", headers=cors)
    scope = (
        live_events.ADMIN if granted.feed == "admin" else live_events.user_scope(granted.user_id)
    )
    return _open(scope, granted.user_id, last_event_id_header or last_event_id, cors)


@router.options("/stream", include_in_schema=False)
def ticket_stream_preflight(origin: str | None = Header(default=None)) -> Response:
    """A browser asks before a reconnect that carries Last-Event-ID, which is
    not a header it may send cross-origin unasked."""
    headers = _cors(origin)
    if "Access-Control-Allow-Origin" in headers:
        headers |= {
            "Access-Control-Allow-Methods": "GET",
            "Access-Control-Allow-Headers": "last-event-id",
            "Access-Control-Max-Age": "600",
        }
    return Response(status_code=204, headers=headers)
