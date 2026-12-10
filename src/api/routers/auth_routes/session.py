"""The caller's own sign-in: who they are, and signing out."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from api import auth
from api.accounts import sessions
from api.auth import require_user
from api.identity import AuthedUser
from api.models import Ok
from api.routers.auth_routes.shapes import CurrentSession, signed_in_user

router = APIRouter()


@router.get("/auth/session")
def current_session(request: Request, user: AuthedUser = Depends(require_user)) -> CurrentSession:
    signed_in = signed_in_user(user)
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
