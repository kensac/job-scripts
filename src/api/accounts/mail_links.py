"""Single-use links mailed to a person: verify an address, reset a password.

They need two things the instance owner supplies: an SMTP relay
(api.outbound_mail) and `JOBTRACKER_PUBLIC_URL` to link to. Without both,
`available()` is false and the routes say so: an account is then active
without verification, and a forgotten password is reset by an administrator.

The link opens the web app's page for the purpose, which posts the token
back to /v1/auth. The token is kept as its sha256; redeeming it marks it used
in the same statement that checks it, so a link works once.
"""

from __future__ import annotations

import datetime
import hashlib
import secrets
from typing import Literal
from urllib.parse import quote

from api import db, instance, outbound_mail

Purpose = Literal["verify", "reset"]

# A verification link waits for the person to open their mail; a week covers
# a weekend away. A reset link is a password in all but name, so it is short:
# an hour, the upper end of OWASP's Forgot Password guidance.
LIFETIMES: dict[Purpose, datetime.timedelta] = {
    "verify": datetime.timedelta(days=7),
    "reset": datetime.timedelta(hours=1),
}

# The web app's pages that take a token from the link.
PAGES: dict[Purpose, str] = {"verify": "auth/verify-email", "reset": "auth/reset-password"}


def available() -> bool:
    return outbound_mail.configured() and instance.public_origin() is not None


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def issue(identity_id: int, purpose: Purpose) -> str:
    """A link for this identity, live for the purpose's lifetime."""
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO account_tokens (identity_id, purpose, token_hash, expires_at) "
        "VALUES (%s, %s, %s, now() + %s)",
        (identity_id, purpose, _hash(token), LIFETIMES[purpose]),
    )
    return f"{instance.PUBLIC_URL}/{PAGES[purpose]}?token={quote(token)}"


def redeem(token: str, purpose: Purpose) -> int | None:
    """The identity a live, unused link names, now marked used, or None."""
    row = db.query_one(
        "UPDATE account_tokens SET used_at = now() "
        "WHERE token_hash = %s AND purpose = %s AND used_at IS NULL AND expires_at > now() "
        "RETURNING identity_id",
        (_hash(token), purpose),
    )
    return row["identity_id"] if row else None


def retire(identity_id: int) -> None:
    """Mark every unused link of this identity used, as replacing its
    password does: each one signs in or sets a password by itself."""
    db.execute(
        "UPDATE account_tokens SET used_at = now() WHERE identity_id = %s AND used_at IS NULL",
        (identity_id,),
    )
