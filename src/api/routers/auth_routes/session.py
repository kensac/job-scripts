"""The caller's own sign-in: who they are, and signing out."""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from api import auth
from api.accounts import sessions
from api.auth import AuthedUser, require_user
from api.models import Ok

router = APIRouter()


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


@router.get("/auth/session")
def current_session(request: Request, user: AuthedUser = Depends(require_user)) -> CurrentSession:
    signed_in = SignedInUser(
        id=user.id,
        sub=user.sub,
        email=user.email,
        name=user.name,
        groups=user.groups,
        is_admin=auth.is_admin(user.groups),
    )
    found: sessions.SessionUser | None = getattr(request.state, "session", None)
    if found is None:
        return CurrentSession(user=signed_in, expires_at=None, csrf_token=None)
    token = request.cookies[sessions.COOKIE]
    return CurrentSession(
        user=signed_in, expires_at=found.expires_at, csrf_token=sessions.csrf_token(token)
    )


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> Ok:
    """End this browser's session and clear its cookie. Answers the same
    whether or not a session was live, so signing out twice is not an error."""
    token = request.cookies.get(sessions.COOKIE, "")
    if token:
        auth.require_same_origin_or_token(request, token)
        sessions.revoke(token)
    sessions.clear_cookie(response)
    return Ok()
