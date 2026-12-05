"""Built-in invitations: an administrator invites an email address, and the
link lets that person create an account while signups are closed.

An invite is a single-use bearer secret, kept as its sha256 like every other
token here. The link is `{JOBTRACKER_PUBLIC_URL}/auth/sign-up?invite=TOKEN`;
the sign-up page passes the token to password signup (`invite` in the body)
or to a provider's start (`?invite=`). Either way the account's address must
be the invited one: for a provider, the email in its ID token, which the
instance owner trusts that provider to vouch for. The invite is consumed
inside the account's creating transaction (api.accounts.users.create), so
one invite makes at most one account. An invite that reached the mail relay
also verifies the address; one passed on by hand does not.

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


def mailed(invite_id: int) -> None:
    db.execute("UPDATE invites SET mailed_at = now() WHERE id = %s", (invite_id,))


@dataclass(frozen=True)
class Claimed:
    id: int
    # The invite was mailed to the address, so the address reaches the person.
    verifies_email: bool


def claim(token: str, *, email: str) -> Claimed | None:
    """Consume an outstanding invite for `email`, or None when the token
    names none or one for another address. Call inside the transaction that
    creates the account and then `record_use`, so a failed creation leaves
    the invite unused and two signups racing on one invite make one account."""
    row = db.query_one(
        "UPDATE invites SET used_at = now() "
        "WHERE token_hash = %s AND used_at IS NULL AND revoked_at IS NULL "
        "AND expires_at > now() AND email = %s "
        "RETURNING id, mailed_at IS NOT NULL AS mailed",
        (_hash(token), email.strip().lower()),
    )
    return Claimed(id=row["id"], verifies_email=row["mailed"]) if row else None


def record_use(invite_id: int, user_id: int) -> None:
    db.execute("UPDATE invites SET used_by = %s WHERE id = %s", (user_id, invite_id))


def outstanding() -> list[dict]:
    return db.query(
        "SELECT id, email, expires_at FROM invites "
        "WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > now() "
        "ORDER BY id DESC"
    )


def revoke(invite_id: int) -> bool:
    """Revoke an outstanding invite; False when there is none by that id."""
    row = db.query_one(
        "UPDATE invites SET revoked_at = now() "
        "WHERE id = %s AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now() "
        "RETURNING id",
        (invite_id,),
    )
    return row is not None
