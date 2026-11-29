"""Who is calling: the identity the proxy forwards, checked and provisioned.

Every route sits behind a proxy that authenticates the person and forwards
their subject, email, name and groups as headers with a shared service token.
require_user trusts those headers only with the token, and provisions the
users row on a person's first request.
"""

from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass

from fastapi import Header

from api import admin_groups, db, metrics, params
from api.problem import refuse

logger = logging.getLogger(__name__)

SERVICE_TOKEN = os.environ.get("JOBTRACKER_SERVICE_TOKEN", "")

# The one admin test. `require_admin` gates routes with it; anything else that
# asks "is this person an admin" calls `is_admin`. The groups are
# api.admin_groups.ADMIN_GROUPS, read here as a module global so a test can
# replace them.
ADMIN_GROUPS = admin_groups.ADMIN_GROUPS


def is_admin(groups: list[str] | None) -> bool:
    return not ADMIN_GROUPS.isdisjoint(groups or ())


@dataclass
class AuthedUser:
    id: int
    sub: str
    email: str
    name: str
    groups: list[str]


def require_service(x_service_token: str = Header(default="")) -> None:
    """Proxy-level auth only, for routes that identify their subject by a
    token in the request (e.g. one-click unsubscribe) rather than headers."""
    if not SERVICE_TOKEN or not hmac.compare_digest(x_service_token, SERVICE_TOKEN):
        raise refuse(401, "UNAUTHORIZED", "invalid service token")


def require_user(
    x_service_token: str = Header(default=""),
    x_user_sub: str = Header(default=""),
    x_user_email: str = Header(default=""),
    x_user_name: str = Header(default=""),
    x_user_groups: str = Header(default=""),
) -> AuthedUser:
    """The person the proxy says is calling, created on their first request
    unless signups are off for them. Refused without the service token or a
    subject, and for a new subject without an email."""
    if not SERVICE_TOKEN or not hmac.compare_digest(x_service_token, SERVICE_TOKEN):
        raise refuse(401, "UNAUTHORIZED", "invalid service token")
    if not x_user_sub:
        raise refuse(401, "UNAUTHORIZED", "missing user subject")
    groups = params.csv(x_user_groups)
    existing = db.query_one("SELECT id FROM users WHERE sub = %s", (x_user_sub,))
    if existing is None and not db.get_config("signups_enabled", True):
        if not is_admin(groups) and "jobtracker-users-internal" not in groups:
            raise refuse(403, "SIGNUPS_DISABLED", "new signups are currently disabled")
    if existing is None and not (x_user_email or "").strip():
        # Provisioning a user is a real side effect, and this endpoint trusts
        # whatever identity the proxy forwards. A malformed or mistyped sub
        # would otherwise mint a phantom user row silently; every genuine
        # identity carries an email, so its absence means the request is wrong.
        raise refuse(400, "IDENTITY_INCOMPLETE", "cannot provision a user without an email")
    row = db.query_one(
        """
        INSERT INTO users (sub, email, name, groups)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (sub) DO UPDATE SET
            email = COALESCE(NULLIF(EXCLUDED.email, ''), users.email),
            name = COALESCE(NULLIF(EXCLUDED.name, ''), users.name),
            groups = EXCLUDED.groups,
            last_seen_at = now()
        RETURNING id, sub, email, name, groups, (xmax = 0) AS is_new
        """,
        (x_user_sub, x_user_email, x_user_name, groups),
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
