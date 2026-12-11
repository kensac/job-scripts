"""Connect, inspect and disconnect a user's Gmail grant.

The browser never sees the client secret: it gets an authorization URL from
/authorize, Google redirects it to a Next.js page, and that page posts the code
back to /callback, where the exchange happens server-side.
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.auth import require_user
from api.identity import AuthedUser
from api.models import Ok
from api.oauth import grants
from api.oauth.authorization import authorization_url
from api.oauth.provider import (
    ProviderError,
    ScopeDeclined,
    StateInvalid,
    client_configured,
    connect_allowed,
    redirect_uris,
)
from api.problem import AI_REFUSALS, refuse

router = APIRouter(prefix="/user/gmail")


def require_connect_access(user: AuthedUser = Depends(require_user)) -> AuthedUser:
    if not connect_allowed(user.groups):
        raise refuse(
            403, "GMAIL_CONNECT_DISABLED", "mailbox connection is not enabled for your groups"
        )
    return user


class AuthorizeRequest(BaseModel):
    redirect_uri: str | None = Field(default=None, max_length=500)


class CallbackRequest(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=1, max_length=4096)


class GmailStatus(BaseModel):
    """The grant as the settings page renders it. `available` is whether the
    caller may connect here: their groups allow it and the instance has a
    Google OAuth client and a callback to connect through
    (GOOGLE_OAUTH_CLIENT_ID and _SECRET, JOBTRACKER_PUBLIC_URL). The rest is about the
    grant, which is why an unavailable mailbox is still a 200 with
    connected=false."""

    available: bool
    connected: bool
    provider: str
    account_email: str | None
    scopes: list[str]
    needs_reconnect: bool
    invalid_reason: str | None
    connected_at: datetime.datetime | None


class AuthorizationUrl(BaseModel):
    authorization_url: str


@router.get("/status")
def gmail_status(user: AuthedUser = Depends(require_user)) -> GmailStatus:
    """Deliberately not gated: a user outside the allowed groups gets
    available=false rather than a 403, so the settings page can render the
    feature as unavailable instead of erroring."""
    available = connect_allowed(user.groups) and client_configured() and bool(redirect_uris())
    return GmailStatus(available=available, **grants.status(user.id))


@router.post("/authorize")
def authorize(
    body: AuthorizeRequest, user: AuthedUser = Depends(require_connect_access)
) -> AuthorizationUrl:
    try:
        url = authorization_url(user_id=user.id, redirect_uri=body.redirect_uri)
    except StateInvalid as exc:
        raise refuse(400, "INVALID_REDIRECT_URI", str(exc)) from exc
    except ProviderError as exc:
        raise refuse(503, "GMAIL_NOT_CONFIGURED", str(exc)) from exc
    return AuthorizationUrl(authorization_url=url)


@router.post("/callback", responses=AI_REFUSALS)
def callback(
    body: CallbackRequest, user: AuthedUser = Depends(require_connect_access)
) -> GmailStatus:
    try:
        grants.exchange_code(user_id=user.id, code=body.code, state=body.state)
    except StateInvalid as exc:
        raise refuse(400, "INVALID_STATE", str(exc)) from exc
    except ScopeDeclined as exc:
        raise refuse(400, "SCOPE_DECLINED", str(exc)) from exc
    except ProviderError as exc:
        raise refuse(502, "PROVIDER_ERROR", str(exc)) from exc
    return GmailStatus(available=True, **grants.status(user.id))


@router.delete("")
def disconnect(user: AuthedUser = Depends(require_user)) -> Ok:
    """Gated on being signed in, not on the feature flag: someone who connected
    a mailbox must still be able to revoke it after the flag is narrowed."""
    # False is a real answer here: there was no grant to revoke.
    return Ok(ok=grants.disconnect(user.id))
