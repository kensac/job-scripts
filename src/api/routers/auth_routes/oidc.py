"""Signing in through an OpenID Connect provider (api.accounts.oidc).

`start` is a browser navigation (and `link`, a signed-in write, answers the
same redirect target as JSON for the page to follow): it seals the flow's state, nonce and PKCE
verifier into a short-lived HttpOnly cookie and redirects to the provider.
The provider redirects back to `callback` on the instance's public URL, which
the web app passes through to this API; the callback checks the state against
the cookie, redeems the code, signs the person in and redirects into the app.
Both answer redirects, never JSON, because a person's browser is following
them: a failure lands on the sign-in page with `?error=CODE`.

The redirect URI registered with a provider is
`{JOBTRACKER_PUBLIC_URL}/api/v1/auth/oidc/{provider}/callback`.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from urllib.parse import quote

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from api import auth, crypto, instance
from api.accounts import federation, oidc, sessions
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import PROVIDER_REFUSALS, refuse
from api.routers.auth_routes.shapes import address

router = APIRouter()
logger = logging.getLogger(__name__)

FLOW_COOKIE = "jt_oidc"
# Ten minutes to sign in at the provider, the same window the Gmail consent
# state allows (api.oauth.provider.STATE_TTL_SECONDS).
_FLOW_SECONDS = 600
SIGN_IN_PAGE = "auth/sign-in"


def redirect_uri(provider_id: str) -> str:
    return f"{instance.PUBLIC_URL}/api/v1/auth/oidc/{provider_id}/callback"


def offered() -> dict[str, oidc.Provider]:
    """The providers a person can use: configured, on an instance with a
    public URL to come back to."""
    return oidc.PROVIDERS if instance.public_origin() is not None else {}


def _safe_return(path: str) -> str:
    """A path inside the app, never another site: `/x` but not `//x` or `/\\x`."""
    if not path.startswith("/") or path.startswith(("//", "/\\")):
        return "/"
    return path


def _to_app(path: str) -> str:
    return f"{instance.PUBLIC_URL}{_safe_return(path)}"


def _failed(code: federation.Failure) -> RedirectResponse:
    response = RedirectResponse(
        f"{instance.PUBLIC_URL}/{SIGN_IN_PAGE}?error={quote(code)}", status_code=303
    )
    response.delete_cookie(FLOW_COOKIE, path="/", httponly=True, secure=True, samesite="lax")
    return response


def _seal(response: Response, flow: oidc.Flow) -> None:
    response.set_cookie(
        FLOW_COOKIE,
        crypto.encrypt(json.dumps(dataclasses.asdict(flow))).decode("ascii"),
        max_age=_FLOW_SECONDS,
        path="/",
        httponly=True,
        secure=True,
        samesite="lax",
    )


@router.get(
    "/auth/oidc/{provider_id}/start",
    response_class=RedirectResponse,
    status_code=303,
    responses={404: {"description": "no such provider"}},
)
def start(
    provider_id: str,
    return_to: str = Query(default="/", max_length=2000),
    invite: str | None = Query(default=None, min_length=1, max_length=200),
) -> RedirectResponse:
    """Leave for the provider to sign in. `invite`, a built-in invitation's
    token from the link, admits a new person while signups are closed."""
    provider = offered().get(provider_id)
    if provider is None:
        raise refuse(404, "NOT_FOUND", "no such sign-in provider")
    flow = oidc.new_flow(
        provider, return_to=_safe_return(return_to), link_user_id=None, invite=invite
    )
    try:
        target = oidc.authorization_url(provider, flow, redirect_uri(provider.id))
    except oidc.ProviderError:
        logger.exception("OIDC provider %s could not start a sign-in", provider.id)
        return _failed("PROVIDER_UNAVAILABLE")
    response = RedirectResponse(target, status_code=303)
    _seal(response, flow)
    return response


class LinkBody(BaseModel):
    return_to: str = Field(default="/", max_length=2000)


class LinkStarted(BaseModel):
    """Where the page sends the browser next: the provider's sign-in."""

    authorization_url: str


@router.post(
    "/auth/oidc/{provider_id}/link",
    responses={404: {"description": "no such provider"}, **PROVIDER_REFUSALS},
)
def start_link(
    provider_id: str,
    body: LinkBody,
    request: Request,
    response: Response,
    user: AuthedUser = Depends(require_user),
) -> LinkStarted:
    """Add this provider to the signed-in person's account. A write, so the
    session's same-origin check applies: another site cannot start a link
    that would attach its own provider account to a visitor's."""
    provider = offered().get(provider_id)
    if provider is None:
        raise refuse(404, "NOT_FOUND", "no such sign-in provider")
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "link a provider from a signed-in browser")
    current: sessions.SessionUser | None = getattr(request.state, "session", None)
    flow = oidc.new_flow(
        provider,
        return_to=_safe_return(body.return_to),
        link_user_id=user.id,
        link_session_id=current.session_id if current else None,
    )
    try:
        target = oidc.authorization_url(provider, flow, redirect_uri(provider.id))
    except oidc.ProviderError as exc:
        raise refuse(502, "PROVIDER_UNAVAILABLE", "the sign-in provider did not answer") from exc
    _seal(response, flow)
    return LinkStarted(authorization_url=target)


def _flow(request: Request, provider_id: str, state: str) -> oidc.Flow | None:
    sealed = request.cookies.get(FLOW_COOKIE, "")
    if not sealed:
        return None
    try:
        payload = json.loads(crypto.decrypt(sealed.encode("ascii"), ttl=_FLOW_SECONDS))
        flow = oidc.Flow(**payload)
    except InvalidToken, ValueError, TypeError, UnicodeEncodeError:
        return None
    if flow.provider != provider_id or not auth.equal(flow.state, state):
        return None
    return flow


@router.get(
    "/auth/oidc/{provider_id}/callback",
    response_class=RedirectResponse,
    status_code=303,
    responses={404: {"description": "no such provider"}},
)
def callback(
    provider_id: str,
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    provider = offered().get(provider_id)
    if provider is None:
        raise refuse(404, "NOT_FOUND", "no such sign-in provider")
    if error:
        return _failed("PROVIDER_REFUSED")
    flow = _flow(request, provider_id, state)
    if flow is None or not code:
        return _failed("SIGN_IN_EXPIRED")
    if flow.link_session_id is not None:
        # A link is the session's write, finished here: signing out or a
        # password change since it started ends it with the session.
        current = sessions.resolve(request.cookies.get(sessions.COOKIE, ""))
        if current is None or current.session_id != flow.link_session_id:
            return _failed("SIGN_IN_EXPIRED")
    try:
        claims = oidc.redeem(provider, flow, code, redirect_uri(provider.id))
    except oidc.ProviderMisconfigured:
        logger.exception("OIDC provider %s cannot sign anyone in as configured", provider.id)
        return _failed("PROVIDER_MISCONFIGURED")
    except oidc.ProviderError:
        logger.exception("OIDC sign-in through %s failed", provider.id)
        return _failed("PROVIDER_UNAVAILABLE")
    try:
        signed_in = federation.sign_in(
            provider, claims, link_user_id=flow.link_user_id, invite=flow.invite
        )
    except federation.Refused as refused:
        return _failed(refused.code)
    response = RedirectResponse(_to_app(flow.return_to), status_code=303)
    response.delete_cookie(FLOW_COOKIE, path="/", httponly=True, secure=True, samesite="lax")
    if flow.link_user_id is None:
        issued = sessions.issue(
            signed_in.user_id,
            user_agent=request.headers.get("user-agent"),
            address=address(request),
        )
        sessions.set_cookie(response, issued)
    return response
