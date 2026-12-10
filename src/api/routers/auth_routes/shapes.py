"""What the sign-in routes answer, shared by the routes that sign a person in
and the one that reports who is signed in."""

from __future__ import annotations

import datetime

from fastapi import Request, Response
from pydantic import BaseModel

from api import identity
from api.accounts import sessions
from api.identity import AuthedUser


class SignedInUser(BaseModel):
    id: int
    sub: str
    email: str
    name: str
    groups: list[str]
    is_admin: bool


class CurrentSession(BaseModel):
    """Who is signed in. `expires_at` and `csrf_token` are null for a proxied
    request, which has no session of this API's. A client sends `csrf_token`
    as `X-CSRF-Token` on a write whose Origin is not this instance's."""

    user: SignedInUser
    expires_at: datetime.datetime | None
    csrf_token: str | None


def signed_in_user(user: AuthedUser) -> SignedInUser:
    return SignedInUser(
        id=user.id,
        sub=user.sub,
        email=user.email,
        name=user.name,
        groups=user.groups,
        is_admin=identity.administers(user),
    )


def address(request: Request) -> str:
    """The caller's network address as uvicorn resolved it. Behind a proxy
    this is the proxy's unless uvicorn trusts its X-Forwarded-For
    (`FORWARDED_ALLOW_IPS`), which the per-address limits depend on."""
    return request.client.host if request.client else "unknown"


def start_session(request: Request, response: Response, user_id: int) -> CurrentSession:
    """Sign this person in on this browser: a new session and its cookie."""
    issued = sessions.issue(
        user_id, user_agent=request.headers.get("user-agent"), address=address(request)
    )
    sessions.set_cookie(response, issued)
    found = sessions.resolve(issued.token)
    assert found is not None
    user = AuthedUser(
        id=found.user_id,
        sub=found.sub,
        email=found.email,
        name=found.name,
        groups=found.groups,
        via="session",
    )
    return CurrentSession(
        user=signed_in_user(user),
        expires_at=issued.expires_at,
        csrf_token=sessions.csrf_token(issued.token),
    )
