"""Who an OpenID Connect sign-in is, and what it may do.

The identity is (issuer, sub). In order:

1. An `oidc` identity with that issuer and subject: that person.
2. A signed-in person adding this provider to their account: linked to them,
   unless another person already holds it.
3. A provider declared to issue the trusted proxy's subjects
   (`PROXY_SUBJECTS`): the person whose `proxy` identity has that subject,
   which is how a person the proxy created reaches their own row.
4. Otherwise a new account, if they are admitted.

An email address never decides any of these.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from api import db, identity
from api.accounts import users as accounts
from api.accounts.oidc import Claims, Provider
from api.config_keys.access import GROUPS_FOLLOW_IDENTITY_PROVIDER, SIGNUPS_ENABLED

logger = logging.getLogger(__name__)

# Every code a sign-in through a provider sends the person back to the
# sign-in page with, as `?error=` (api.routers.auth_routes.oidc). The web app
# words each one (web/lib/identity/words.ts); tests/test_accounts_oidc.py
# fails on a code it does not.
Failure = Literal[
    "PROVIDER_REFUSED",
    "PROVIDER_UNAVAILABLE",
    "PROVIDER_MISCONFIGURED",
    "SIGN_IN_EXPIRED",
    "NOT_IN_USER_GROUP",
    "IDENTITY_TAKEN",
    "SIGNUPS_DISABLED",
    "INVITE_INVALID",
]


class Refused(Exception):
    def __init__(self, code: Failure, message: str):
        super().__init__(message)
        self.code: Failure = code
        self.message = message


@dataclass(frozen=True)
class SignedIn:
    user_id: int
    created: bool


# Providers whose claim has already been warned about, so a collision is
# logged once per process rather than at every sign-in.
_warned_collisions: set[str] = set()


def _from_claim(provider: Provider, claimed: list[str]) -> set[str]:
    """The groups a provider's claim gives a person. A provider's groups never
    make anyone an administrator by name: on a provider where people create
    their own groups, anyone could create one named like an admin group. The
    instance's admin groups are dropped from the claim, and the one way in is
    the provider's explicit `ADMIN_GROUP` mapping, which adds the instance's
    admin group when the claim holds the mapped one."""
    groups = set(claimed)
    dropped = (groups & identity.ADMIN_GROUPS) - {provider.admin_group}
    if dropped and provider.id not in _warned_collisions:
        _warned_collisions.add(provider.id)
        logger.warning(
            "provider %s sent groups named like this instance's admin groups (%s); "
            "they are dropped, and only its ADMIN_GROUP mapping grants administration",
            provider.id,
            ", ".join(sorted(dropped)),
        )
    groups -= identity.ADMIN_GROUPS
    if provider.admin_group and provider.admin_group in claimed:
        groups.add(identity.GRANTED_ADMIN_GROUP)
    return groups


def _groups(provider: Provider, claims: Claims, current: list[str] | None) -> list[str] | None:
    """The groups to store after this sign-in, or None to leave them as they
    are. `current` is None for an account this sign-in creates.

    The claim, when the provider sends it, gives a new account its groups.
    After that the instance owns them and an administrator edits them, unless
    `groups_follow_identity_provider` is on: then the claim replaces them at
    every sign-in. With an admin group mapped the claim then also takes
    administration away; without one it cannot, so an administrator the
    instance made keeps the admin group."""
    if claims.groups is None:
        return None
    if current is not None and not GROUPS_FOLLOW_IDENTITY_PROVIDER.read():
        return None
    groups = _from_claim(provider, claims.groups)
    if current is not None and not provider.admin_group:
        groups |= identity.ADMIN_GROUPS.intersection(current)
    return sorted(groups)


def sign_in(
    provider: Provider, claims: Claims, *, link_user_id: int | None, invite: str | None = None
) -> SignedIn:
    if provider.user_group and (claims.groups is None or provider.user_group not in claims.groups):
        raise Refused("NOT_IN_USER_GROUP", f"{provider.name} does not admit you to this instance")
    owner = db.query_one(
        "SELECT user_id FROM user_identities WHERE kind = 'oidc' AND issuer = %s AND subject = %s",
        (claims.issuer, claims.subject),
    )
    user_id: int | None = owner["user_id"] if owner else None
    if link_user_id is not None:
        if user_id is not None and user_id != link_user_id:
            raise Refused("IDENTITY_TAKEN", "that account is already linked to another person")
        user_id = link_user_id
    if user_id is None and provider.proxy_subjects:
        proxied = db.query_one(
            "SELECT user_id FROM user_identities "
            "WHERE kind = 'proxy' AND issuer = '' AND subject = %s",
            (claims.subject,),
        )
        user_id = proxied["user_id"] if proxied else None
    if user_id is None:
        return _create(provider, claims, invite=invite)
    with db.transaction():
        db.execute(
            "INSERT INTO user_identities (user_id, kind, issuer, subject, last_used_at) "
            "VALUES (%s, 'oidc', %s, %s, now()) "
            "ON CONFLICT (kind, issuer, subject) DO UPDATE SET last_used_at = now()",
            (user_id, claims.issuer, claims.subject),
        )
        row = db.query_one("SELECT groups FROM users WHERE id = %s FOR UPDATE", (user_id,))
        assert row is not None
        groups = _groups(provider, claims, row["groups"] or [])
        db.execute(
            "UPDATE users SET groups = COALESCE(%s, groups), "
            "name = COALESCE(NULLIF(name, ''), NULLIF(%s, '')), "
            "email = COALESCE(NULLIF(email, ''), NULLIF(%s, '')), last_seen_at = now() "
            "WHERE id = %s",
            (groups, claims.name, claims.email, user_id),
        )
    return SignedIn(user_id=user_id, created=False)


def _create(provider: Provider, claims: Claims, *, invite: str | None) -> SignedIn:
    groups = _groups(provider, claims, None) or []
    admitted = (
        SIGNUPS_ENABLED.read()
        or bool(provider.user_group)
        or identity.may_enter_while_closed(groups)
    )
    try:
        created = accounts.create(
            email=claims.email,
            name=claims.name,
            groups=groups,
            identity=accounts.NewIdentity(
                kind="oidc", issuer=claims.issuer, subject=claims.subject
            ),
            admitted=admitted,
            # A provider that issues the proxy's subjects gives the account
            # that subject, and a proxy identity, so a proxied request by the
            # same person reaches this row.
            sub=claims.subject if provider.proxy_subjects else None,
            invite=invite,
        )
    except accounts.SignupsClosed:
        raise Refused("SIGNUPS_DISABLED", "new signups are by invite only") from None
    except accounts.InviteInvalid:
        raise Refused("INVITE_INVALID", "this invitation is used, expired or revoked") from None
    except accounts.IdentityTaken:
        # Another sign-in by the same person won the race: they exist now.
        return sign_in(provider, claims, link_user_id=None)
    if provider.proxy_subjects:
        db.execute(
            "INSERT INTO user_identities (user_id, kind, issuer, subject) "
            "VALUES (%s, 'proxy', '', %s) ON CONFLICT (kind, issuer, subject) DO NOTHING",
            (created.user_id, claims.subject),
        )
    return SignedIn(user_id=created.user_id, created=True)
