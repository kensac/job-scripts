"""Personal access tokens: `Authorization: Bearer jt_...`.

A person mints one per device from a signed-in browser, names it, sees it
once, and revokes it from the same list. The table holds the token's sha256.
A token does not expire on its own; revoking it, a password change or
reset, or deleting the account ends it. It acts as its person for everything except administration
(api.routers.admin.shared.require_admin), minting further tokens,
revoking any token but itself, and changing how the account signs in (the
password, a linked provider), so a token lifted from a device cannot widen
itself or sign its person out elsewhere.

The `jt_` prefix lets secret scanners recognise a leaked token.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from api import db

PREFIX = "jt_"


@dataclass(frozen=True)
class TokenUser:
    token_id: int
    user_id: int
    sub: str
    email: str
    name: str
    groups: list[str]


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def mint(user_id: int, name: str) -> tuple[int, str]:
    """A new token's id and the token itself, which is never readable again."""
    token = PREFIX + secrets.token_urlsafe(32)
    row = db.query_one(
        "INSERT INTO access_tokens (user_id, name, token_hash) VALUES (%s, %s, %s) RETURNING id",
        (user_id, name, _hash(token)),
    )
    assert row is not None
    return row["id"], token


def resolve(token: str) -> TokenUser | None:
    """The person a live token belongs to, marking both as seen."""
    if not token.startswith(PREFIX):
        return None
    row = db.query_one(
        """
        WITH t AS (
            UPDATE access_tokens SET last_used_at = now()
            WHERE token_hash = %s AND revoked_at IS NULL
            RETURNING id, user_id
        )
        UPDATE users u SET last_seen_at = now() FROM t
        WHERE u.id = t.user_id AND u.deleting_at IS NULL
        RETURNING t.id AS token_id, u.id, u.sub, u.email, u.name, u.groups
        """,
        (_hash(token),),
    )
    if row is None:
        return None
    return TokenUser(
        token_id=row["token_id"],
        user_id=row["id"],
        sub=row["sub"],
        email=row["email"] or "",
        name=row["name"] or "",
        groups=row["groups"] or [],
    )


def revoke_all(user_id: int) -> None:
    """Revoke every live token of this person, as a password change or reset
    does: whoever held the password may have minted one."""
    db.execute(
        "UPDATE access_tokens SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    )


def revoke(user_id: int, token_id: int) -> bool:
    """Revoke one of this person's live tokens; False when they hold no such token."""
    row = db.query_one(
        "UPDATE access_tokens SET revoked_at = now() "
        "WHERE id = %s AND user_id = %s AND revoked_at IS NULL RETURNING id",
        (token_id, user_id),
    )
    return row is not None
