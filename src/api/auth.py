"""Who is calling: a session this API issued, or the identity a trusted proxy
forwards.

A request carrying `X-Service-Token` is a proxied one: a proxy in front
authenticated the person and forwards their subject, email, name and groups
as headers with the shared service token. require_user trusts those headers
only with the token, and provisions the users row on a person's first
request. The groups header gives that new row its groups; after that the
instance owns them and an administrator edits them, unless
`groups_follow_identity_provider` is on, when the header replaces them at
every request. The proxy is the deployment's own and holds the service
token, so its groups are trusted as sent, admin groups included: unlike a
sign-in provider's claim (api.accounts.federation), it needs no mapping to
grant administration.

A request without it is authenticated by its `jt_session` cookie
(api.accounts.sessions), and the person's groups are the ones stored on their
row. The resolved session is left on `request.state.session` for the routes
that report on it. A cookie is sent by the browser whatever page made the request, so a
cookie-authenticated write must also come from this instance's own origin or
carry the session's CSRF token.

A request with `Authorization: Bearer` is authenticated by a personal access
token (api.accounts.access_tokens), for a device such as the extension.

All three resolve to the same AuthedUser.
"""

from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass
from typing import Literal

from fastapi import Header, Request

from api import admin_groups, db, instance, metrics, params
from api.accounts import access_tokens, sessions
from api.accounts import users as accounts_users
from api.problem import refuse

logger = logging.getLogger(__name__)

SERVICE_TOKEN = os.environ.get("JOBTRACKER_SERVICE_TOKEN", "")

# The one admin test. `require_admin` gates routes with it; anything else that
# asks "is this person an admin" calls `is_admin`. The groups are
# api.admin_groups.ADMIN_GROUPS, read here as a module global so a test can
# replace them.
ADMIN_GROUPS = admin_groups.ADMIN_GROUPS

CSRF_HEADER = "X-CSRF-Token"

# The methods a browser lets any page send cross-site with cookies attached
# that change nothing by definition (RFC 9110 section 9.2.1).
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def equal(a: str, b: str) -> bool:
    """A constant-time comparison of two header values. Starlette decodes
    headers as latin-1, and compare_digest refuses a non-ASCII str, so the
    bytes are compared: a stray byte is a mismatch, not a 500."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def is_admin(groups: list[str] | None) -> bool:
    return not ADMIN_GROUPS.isdisjoint(groups or ())


def administers(user: AuthedUser) -> bool:
    """Whether this request may act as an administrator: the person is in an
    admin group and did not authenticate with a personal access token."""
    return user.via != "token" and is_admin(user.groups)


def groups_follow_identity_provider() -> bool:
    """Whether the proxy's `X-User-Groups` and a provider's groups claim
    replace a person's stored groups at every request or sign-in. Off, they
    give an account its groups when it is created, and from then on only an
    administrator changes them."""
    return bool(db.get_config("groups_follow_identity_provider"))


def may_enter_while_closed(groups: list[str] | None) -> bool:
    """Whether these groups get an account while signups are closed."""
    return is_admin(groups) or not admin_groups.INTERNAL_GROUPS.isdisjoint(groups or ())


@dataclass
class AuthedUser:
    id: int
    sub: str
    email: str
    name: str
    groups: list[str]
    # How the request proved who it is. A personal access token is a
    # device's credential: it may not administer or mint more tokens.
    via: Literal["proxy", "session", "token"] = "proxy"
    # The access token that authenticated the request, when via is "token".
    token_id: int | None = None


def require_user(
    request: Request,
    x_service_token: str = Header(default=""),
    x_user_sub: str = Header(default=""),
    x_user_email: str = Header(default=""),
    x_user_name: str = Header(default=""),
    x_user_groups: str = Header(default=""),
) -> AuthedUser:
    """The person calling: through the proxy when the request carries the
    service token, through a personal access token when it carries
    `Authorization: Bearer`, otherwise through their session cookie."""
    if x_service_token:
        user = _proxied(x_service_token, x_user_sub, x_user_email, x_user_name, x_user_groups)
    else:
        scheme, _, credential = (request.headers.get("authorization") or "").partition(" ")
        user = (
            _bearer(request, credential.strip())
            if scheme.lower() == "bearer"
            else _session(request)
        )
    # Who an unhandled error in this request happened to (app._capture_unhandled).
    request.state.user_id = user.id
    return user


def _bearer(request: Request, token: str) -> AuthedUser:
    """A personal access token (api.accounts.access_tokens). No CSRF check:
    a browser never attaches a bearer token on its own, so a page on
    another site cannot send one it does not hold."""
    found = access_tokens.resolve(token)
    if found is None:
        raise refuse(401, "UNAUTHORIZED", "the access token is not valid or was revoked")
    return AuthedUser(
        id=found.user_id,
        sub=found.sub,
        email=found.email,
        name=found.name,
        groups=found.groups,
        via="token",
        token_id=found.token_id,
    )


def _session(request: Request) -> AuthedUser:
    token = request.cookies.get(sessions.COOKIE, "")
    if not token:
        raise refuse(401, "UNAUTHORIZED", "sign in required")
    # Before the session is resolved, so a refused write does not count as
    # the person being active.
    if request.method not in _SAFE_METHODS:
        require_same_origin_or_token(request, token)
    found = sessions.resolve(token)
    if found is None:
        raise refuse(401, "UNAUTHORIZED", "sign in required")
    request.state.session = found
    return AuthedUser(
        id=found.user_id,
        sub=found.sub,
        email=found.email,
        name=found.name,
        groups=found.groups,
        via="session",
    )


def require_same_origin_or_token(request: Request, token: str) -> None:
    """Refuse a cookie-authenticated write unless the page that sent it is
    this instance's, by its Origin header, or the caller read the session's
    CSRF token from /v1/auth/session.

    Browsers send Origin on every cross-origin request and on every
    same-origin one that is not GET or HEAD, and no page can set it. The
    extension's background worker sends its own extension origin, so it uses
    the token."""
    origin = (request.headers.get("origin") or "").lower()
    expected = instance.public_origin()
    if origin and expected is not None and equal(origin, expected):
        return
    if sessions.csrf_matches(token, request.headers.get(CSRF_HEADER, "")):
        return
    raise refuse(
        403,
        "CSRF_REFUSED",
        "a signed-in write must come from this instance or carry its CSRF token",
    )


def refuse_cross_site(request: Request) -> None:
    """For a write that signs someone in before any session exists: refuse
    one another site's page sent, so a page cannot sign a visitor into an
    account of its choosing. A request with no Origin is not a browser's
    cross-site write, and without a public URL there is nothing to compare."""
    origin = (request.headers.get("origin") or "").lower()
    expected = instance.public_origin()
    if origin and expected is not None and not equal(origin, expected):
        raise refuse(403, "CSRF_REFUSED", "sign-in must come from this instance")


def _proxied(
    x_service_token: str,
    x_user_sub: str,
    x_user_email: str,
    x_user_name: str,
    x_user_groups: str,
) -> AuthedUser:
    """The person the proxy says is calling, created on their first request
    unless signups are off for them. Refused without the service token or a
    subject, and for a new subject without an email."""
    if not SERVICE_TOKEN or not equal(x_service_token, SERVICE_TOKEN):
        raise refuse(401, "UNAUTHORIZED", "invalid service token")
    if not x_user_sub:
        raise refuse(401, "UNAUTHORIZED", "missing user subject")
    groups = params.csv(x_user_groups)
    existing = db.query_one("SELECT id, deleting_at FROM users WHERE sub = %s", (x_user_sub,))
    if existing is not None and existing["deleting_at"] is not None:
        # The proxy may keep forwarding a deleted person's subject: refused,
        # not given their account back (api.accounts.deletion).
        raise refuse(403, "ACCOUNT_DELETED", "this account has been deleted")
    if existing is None and not db.get_config("signups_enabled"):
        if not may_enter_while_closed(groups) and not accounts_users.instance_is_empty():
            raise refuse(403, "SIGNUPS_DISABLED", "new signups are currently disabled")
    if existing is None and not (x_user_email or "").strip():
        # Provisioning a user is a real side effect, and this endpoint trusts
        # whatever identity the proxy forwards. A malformed or mistyped sub
        # would otherwise mint a phantom user row silently; every genuine
        # identity carries an email, so its absence means the request is wrong.
        raise refuse(400, "IDENTITY_INCOMPLETE", "cannot provision a user without an email")
    # The proxy identity is written with the row and kept on every request: a
    # conflicting insert writes nothing, and a row an older image created
    # without one gains it on the person's next request. The header's groups
    # are the new row's; an existing row keeps its own unless the identity
    # provider owns them (groups_follow_identity_provider).
    row = db.query_one(
        """
        WITH u AS (
            INSERT INTO users (sub, email, name, groups)
            VALUES (%(sub)s, %(email)s, %(name)s, %(groups)s)
            ON CONFLICT (sub) DO UPDATE SET
                email = COALESCE(NULLIF(EXCLUDED.email, ''), users.email),
                name = COALESCE(NULLIF(EXCLUDED.name, ''), users.name),
                groups = CASE WHEN %(sync)s THEN EXCLUDED.groups ELSE users.groups END,
                last_seen_at = now()
            RETURNING id, sub, email, name, groups, (xmax = 0) AS is_new
        ), identity AS (
            INSERT INTO user_identities (user_id, kind, issuer, subject)
            SELECT id, 'proxy', '', sub FROM u
            ON CONFLICT (kind, issuer, subject) DO NOTHING
        )
        SELECT * FROM u
        """,
        {
            "sub": x_user_sub,
            "email": x_user_email,
            "name": x_user_name,
            "groups": groups,
            "sync": groups_follow_identity_provider(),
        },
    )
    assert row is not None
    if row["is_new"]:
        # Loud on purpose: a new user appearing is either a real signup or a
        # bug in whatever forwarded the identity, and both are worth seeing.
        metrics.USERS_PROVISIONED.inc()
        logger.warning(
            "provisioned new user id=%s email=%s groups=%s",
            row["id"],
            row["email"],
            groups,
        )
    return AuthedUser(
        id=row["id"],
        sub=row["sub"],
        email=row["email"] or "",
        name=row["name"] or "",
        groups=row["groups"] or [],
    )
