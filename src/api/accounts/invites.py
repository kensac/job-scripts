"""Built-in invitations: an administrator invites an email address, and the
link lets that person create an account while signups are closed.

An invite is a single-use bearer secret, kept as its sha256 like every other
token here. The link is `{JOBTRACKER_PUBLIC_URL}/auth/sign-up?invite=TOKEN`;
the sign-up page passes the token to password signup (`invite` in the body,
which must then use the invited address) or to a provider's start
(`?invite=`). It is consumed inside the account's creating transaction
(api.accounts.users.create), so one invite makes at most one account.

An instance that enrolls people through Authentik instead sets the
`AUTHENTIK_*` invite variables (api.routers.admin.people_invites).
"""

from __future__ import annotations

import datetime
import hashlib
import secrets
from dataclasses import dataclass

from api import db, instance

# How long an invitation link stays usable.
LIFETIME = datetime.timedelta(days=7)
SIGN_UP_PAGE = "auth/sign-up"


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def available() -> bool:
    """Whether built-in invites can make a link: the instance knows its
    public address."""
    return instance.public_origin() is not None


def link(token: str) -> str:
    return f"{instance.PUBLIC_URL}/{SIGN_UP_PAGE}?invite={token}"


@dataclass(frozen=True)
class Issued:
    id: int
    token: str
    expires_at: datetime.datetime


def issue(email: str, created_by: int) -> Issued:
    token = secrets.token_urlsafe(32)
    row = db.query_one(
        "INSERT INTO invites (email, token_hash, created_by, expires_at) "
        "VALUES (%s, %s, %s, now() + %s) RETURNING id, expires_at",
        (email, _hash(token), created_by, LIFETIME),
    )
    assert row is not None
    return Issued(id=row["id"], token=token, expires_at=row["expires_at"])


@dataclass(frozen=True)
class Claimed:
    id: int
    email: str


def claim(token: str, *, email: str | None) -> Claimed | None:
    """Consume an outstanding invite, or None when the token names none (or,
    with `email`, one for another address). Call inside the transaction that
    creates the account and then `record_use`, so a failed creation leaves
    the invite unused and two signups racing on one invite make one account."""
    row = db.query_one(
        "UPDATE invites SET used_at = now() "
        "WHERE token_hash = %s AND used_at IS NULL AND revoked_at IS NULL "
        "AND expires_at > now() AND (%s::text IS NULL OR email = %s) "
        "RETURNING id, email",
        (_hash(token), email, email),
    )
    return Claimed(id=row["id"], email=row["email"]) if row else None


def record_use(invite_id: int, user_id: int) -> None:
    db.execute("UPDATE invites SET used_by = %s WHERE id = %s", (user_id, invite_id))


def outstanding() -> list[dict]:
    return db.query(
        "SELECT id, email, expires_at FROM invites "
        "WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > now() "
        "ORDER BY id DESC"
    )


def revoke(invite_id: int) -> None:
    db.execute(
        "UPDATE invites SET revoked_at = now() "
        "WHERE id = %s AND used_at IS NULL AND revoked_at IS NULL",
        (invite_id,),
    )
