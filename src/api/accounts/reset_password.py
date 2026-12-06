"""An administrator's password reset, for an instance that cannot mail a
reset link or a person who cannot receive one.

    docker compose exec api python -m api.accounts.reset_password owner@example.com

From the command line it needs only the database: no SMTP, no sign-in, so
the owner of a single-person instance who forgot their password gets back
in. `POST /v1/admin/users/{user_id}/password` does the same for an
administrator who is signed in.

The new password is generated and shown once, never chosen: a password
given as an argument lands in shell history and in the process list, and a
generated one cannot be weak. The person signs in with it and sets their own
(`POST /v1/auth/password`). Every session and access token of the account
ends, as a mailed reset ends them, since whoever knew the old password may
hold one, and earlier failed sign-ins stop counting toward the account's
limit (api.accounts.attempts), so the person is not locked out of the new
password by guesses at the old one.
"""

from __future__ import annotations

import argparse
import logging
import secrets
import sys

from api import db
from api.accounts import access_tokens, passwords, sessions

logger = logging.getLogger(__name__)

# 18 bytes is 144 bits, 24 url-safe characters: far past any guessing rate,
# and short enough to read off a terminal and type once.
_GENERATED_BYTES = 18

COMMAND = "docker compose exec api python -m api.accounts.reset_password <email>"


def reset(user_id: int, *, keep_session_id: int | None = None) -> str | None:
    """Give this person's password account a new generated password and end
    every session but `keep_session_id`, and every access token. The new
    password, or None when the person has no password account.

    The address counts as verified from here, as a followed reset link makes
    it: the administrator hands the password to its owner, and an account
    left awaiting a link the instance can no longer mail could never sign
    in."""
    password = secrets.token_urlsafe(_GENERATED_BYTES)
    hashed = passwords.hash_password(password)
    with db.transaction():
        row = db.query_one(
            "UPDATE user_identities SET password_hash = %s, "
            "email_verified_at = COALESCE(email_verified_at, now()), "
            "password_reset_at = now() "
            "WHERE user_id = %s AND kind = 'password' RETURNING id",
            (hashed, user_id),
        )
        if row is None:
            return None
        sessions.revoke_others(user_id, keep_session_id=keep_session_id)
        access_tokens.revoke_all(user_id)
    return password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m api.accounts.reset_password",
        description="Set a new, generated password for a password account and end its sessions.",
    )
    parser.add_argument("email", help="the email the account signs in with")
    args = parser.parse_args(argv)
    email = args.email.strip().lower()
    row = db.query_one(
        "SELECT user_id FROM user_identities "
        "WHERE kind = 'password' AND issuer = '' AND subject = %s",
        (email,),
    )
    password = reset(row["user_id"]) if row else None
    if row is None or password is None:
        print(f"No account signs in with {email} and a password.", file=sys.stderr)
        return 1
    logger.info("password of user %s reset from the command line", row["user_id"])
    print(f"New password for {email}, shown once:\n\n    {password}\n")
    print("Sign in with it, then change it. Every session and access token of the account ended.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from core.pool import pool

    try:
        raise SystemExit(main())
    finally:
        pool.close()
