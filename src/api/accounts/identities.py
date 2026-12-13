"""Removing a way a person signs in, without removing their way back in.

A `proxy` identity belongs to the proxy in front of the instance and is not
removed here. Nor is the last identity that can sign the person in through
/v1/auth now: a provider still configured, or a password while password
sign-in is on for them. Adding one is signing up (api.accounts.users) or
linking a provider (api.accounts.federation).
"""

from __future__ import annotations

from api import db
from api.accounts import oidc
from api.config_keys.access import PASSWORD_LOGIN_ENABLED
from api.identity import is_admin


class UnknownIdentity(LookupError):
    pass


class ProxyIdentity(Exception):
    """The proxy in front of the instance owns it."""


class LastIdentity(Exception):
    """No other identity could sign the person in."""


def _usable(kind: str, issuer: str, groups: list[str]) -> bool:
    """Whether an identity of this kind and issuer can sign a person in
    `groups` in through /v1/auth now: a provider still configured, or a
    password while password sign-in is on for them."""
    if kind == "oidc":
        return any(p.issuer == issuer for p in oidc.PROVIDERS.values())
    if kind == "password":
        return PASSWORD_LOGIN_ENABLED.read() or is_admin(groups)
    return False


def remove(user_id: int, identity_id: int, *, groups: list[str]) -> None:
    """Remove this identity of the person `user_id`, whose groups are
    `groups`. Raises UnknownIdentity, ProxyIdentity or LastIdentity and
    changes nothing. The person's identities are locked while it decides, so
    two removals at once cannot each leave the other as the last."""
    with db.transaction():
        rows = db.query(
            "SELECT id, kind, issuer FROM user_identities WHERE user_id = %s FOR UPDATE",
            (user_id,),
        )
        target = next((r for r in rows if r["id"] == identity_id), None)
        if target is None:
            raise UnknownIdentity(identity_id)
        if target["kind"] == "proxy":
            raise ProxyIdentity
        if not any(
            r["id"] != identity_id and _usable(r["kind"], r["issuer"], groups) for r in rows
        ):
            raise LastIdentity
        db.execute("DELETE FROM user_identities WHERE id = %s", (identity_id,))
