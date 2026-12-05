"""Signing in through an OpenID Connect provider (api.accounts.oidc).

`start` is a browser navigation: it seals the flow's state, nonce and PKCE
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
from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse

from api import auth, crypto, instance
from api.accounts import federation, oidc, sessions
from api.problem import refuse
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


def _failed(code: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{instance.PUBLIC_URL}/{SIGN_IN_PAGE}?error={quote(code)}", status_code=303
    )
    response.delete_cookie(FLOW_COOKIE, path="/", httponly=True, secure=True, samesite="lax")
    return response


@router.get(
    "/auth/oidc/{provider_id}/start",
    response_class=RedirectResponse,
    status_code=303,
    responses={404: {"description": "no such provider"}},
)
def start(
    provider_id: str,
    request: Request,
    return_to: str = Query(default="/", max_length=2000),
    link: bool = False,
) -> RedirectResponse:
    """Leave for the provider. With `link=true` a signed-in person adds this
    provider to their own account instead of signing in."""
    provider = offered().get(provider_id)
    if provider is None:
        raise refuse(404, "NOT_FOUND", "no such sign-in provider")
    link_user_id = None
    if link:
        found = sessions.resolve(request.cookies.get(sessions.COOKIE, ""))
        if found is None:
            return _failed("SIGN_IN_REQUIRED")
        link_user_id = found.user_id
    flow = oidc.new_flow(provider, return_to=_safe_return(return_to), link_user_id=link_user_id)
    try:
        target = oidc.authorization_url(provider, flow, redirect_uri(provider.id))
    except oidc.ProviderError:
        logger.exception("OIDC provider %s could not start a sign-in", provider.id)
        return _failed("PROVIDER_UNAVAILABLE")
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        FLOW_COOKIE,
        crypto.encrypt(json.dumps(dataclasses.asdict(flow))).decode("ascii"),
        max_age=_FLOW_SECONDS,
        path="/",
        httponly=True,
        secure=True,
        samesite="lax",
    )
    return response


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
    try:
        claims = oidc.redeem(provider, flow, code, redirect_uri(provider.id))
    except oidc.ProviderError:
        logger.exception("OIDC sign-in through %s failed", provider.id)
        return _failed("PROVIDER_UNAVAILABLE")
    try:
        signed_in = federation.sign_in(provider, claims, link_user_id=flow.link_user_id)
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
