"""Password hashing, and every write to a password identity: a sign-in, a
verified address, and replacing the stored password.

Hashing is argon2id through argon2-cffi, at its RFC 9106 low-memory profile
(64 MiB, 3 passes, 4 lanes), which is the library's default.

`verify` always runs one argon2 verification, against a hash of a random
password when the account does not exist, so a failed sign-in takes the same
time whether or not the email holds an account.
"""

from __future__ import annotations

import secrets
from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from api import db
from api.accounts import access_tokens, mail_links, sessions

_hasher = PasswordHasher()

# NIST SP 800-63B section 3.1.1.2: at least 8 characters, and accept at least
# 64. The upper bound only stops a request from making argon2 hash megabytes.
MIN_LENGTH = 8
MAX_LENGTH = 1024


def hash_password(password: str) -> str:
    return _hasher.hash(password)


@cache
def _absent_account_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(32))


def verify(stored_hash: str | None, password: str) -> bool:
    """Whether `password` matches. With no stored hash this still spends one
    verification and answers False."""
    try:
        return _hasher.verify(stored_hash or _absent_account_hash(), password) and bool(stored_hash)
    except VerifyMismatchError, VerificationError, InvalidHashError:
        return False


def record_sign_in(identity_id: int, stored_hash: str, password: str) -> None:
    """A sign-in with `password`, already verified against `stored_hash`:
    the identity was used now, and once the library's parameters have moved
    past the stored hash's, `password` is stored hashed at the current ones."""
    fresh = hash_password(password) if _hasher.check_needs_rehash(stored_hash) else None
    db.execute(
        "UPDATE user_identities SET password_hash = COALESCE(%s, password_hash), "
        "last_used_at = now() WHERE id = %s",
        (fresh, identity_id),
    )


def verify_address(identity_id: int) -> int:
    """The address of this identity is known to reach its person: a mailed
    link was followed, or there was nobody yet to protect it from. The first
    time it was proved is kept. The person's id."""
    row = db.query_one(
        "UPDATE user_identities SET email_verified_at = COALESCE(email_verified_at, now()) "
        "WHERE id = %s RETURNING user_id",
        (identity_id,),
    )
    if row is None:
        raise LookupError(f"no identity {identity_id}")
    return row["user_id"]


def replace(
    identity_id: int, password_hash: str, *, keep_session_id: int | None, reset: bool
) -> int:
    """Store a new password hash on this password identity and end every
    session of its person but `keep_session_id`, every access token, and
    every mailed link not yet followed: whoever held the old password may
    hold any of them. One transaction, so a
    password changed because it leaked never stands while the leak's sessions
    live on. Called inside a transaction that redeemed a mailed link, a
    failure here leaves the link unused too.

    `reset`, for a followed reset link or an administrator's reset: the
    address counts as verified, and earlier failed sign-ins stop counting
    toward the account's limit (api.accounts.attempts). The person's id."""
    with db.transaction():
        row = db.query_one(
            "UPDATE user_identities SET password_hash = %(hash)s, "
            "email_verified_at = CASE WHEN %(reset)s THEN COALESCE(email_verified_at, now()) "
            "ELSE email_verified_at END, "
            "password_reset_at = CASE WHEN %(reset)s THEN now() ELSE password_reset_at END "
            "WHERE id = %(id)s AND kind = 'password' RETURNING user_id",
            {"hash": password_hash, "reset": reset, "id": identity_id},
        )
        if row is None:
            raise LookupError(f"no password identity {identity_id}")
        sessions.revoke_others(row["user_id"], keep_session_id=keep_session_id)
        access_tokens.revoke_all(row["user_id"])
        mail_links.retire(identity_id)
    return row["user_id"]
