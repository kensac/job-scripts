"""Sign-in attempt limits, per account and per address.

Every attempt is recorded in auth_attempts. One is refused before its
password is checked once the submitted email has failed a sign-in or a
password change `login_failures_per_account_hourly` times in the last hour,
or the address has made `auth_attempts_per_address_hourly` attempts of any
kind. A completed password reset (a followed mailed link, or an
administrator's) starts the account's count again, so its owner signs in with
the new password at once; asking for a reset link does not, so whoever is
guessing cannot clear the count, and a locked account may still ask for one. Counting by
the submitted email, not by account, means the limit behaves the same whether
or not the email holds an account.
"""

from __future__ import annotations

from typing import Literal

from api import db
from api.config_keys.access import (
    AUTH_ATTEMPTS_PER_ADDRESS_HOURLY,
    LOGIN_FAILURES_PER_ACCOUNT_HOURLY,
)
from api.problem import refuse

Kind = Literal["login", "signup", "password_change", "password_reset"]


def begin(kind: Kind, email: str, address: str) -> int:
    """Record an attempt as failed, then refuse it if it is over a limit.

    The row is written before the limits are counted and before the password
    is checked, so concurrent attempts count each other: of many at once,
    the ones past the limit are refused rather than all passing a count
    taken before any of them was recorded. `succeeded` marks it otherwise
    once it is."""
    row = db.query_one(
        "INSERT INTO auth_attempts (kind, email, address, succeeded) "
        "VALUES (%s, %s, %s, false) RETURNING id",
        (kind, email, address),
    )
    assert row is not None
    counts = db.query_one(
        """
        SELECT
            (SELECT count(*) FROM auth_attempts
             WHERE email = %(email)s AND kind IN ('login', 'password_change') AND NOT succeeded
               AND created_at > now() - interval '1 hour' AND id <> %(id)s
               AND created_at > COALESCE(
                   (SELECT password_reset_at FROM user_identities
                    WHERE kind = 'password' AND issuer = '' AND subject = %(email)s),
                   '-infinity')) AS email_failures,
            (SELECT count(*) FROM auth_attempts
             WHERE address = %(address)s AND created_at > now() - interval '1 hour'
               AND id <> %(id)s) AS address_attempts
        """,
        {"email": email, "address": address, "id": row["id"]},
    )
    assert counts is not None
    # The per-account limit stops guessing at a password. Asking for a reset
    # link guesses nothing, and it is the way out the refusal names, so only
    # the per-address limit applies to it.
    account_locked = (
        kind != "password_reset"
        and counts["email_failures"] >= LOGIN_FAILURES_PER_ACCOUNT_HOURLY.read()
    )
    if account_locked or counts["address_attempts"] >= AUTH_ATTEMPTS_PER_ADDRESS_HOURLY.read():
        raise refuse(
            429,
            "TOO_MANY_ATTEMPTS",
            "too many attempts; wait an hour or reset the password",
            headers={"Retry-After": "3600"},
        )
    return row["id"]


def succeeded(attempt_id: int) -> None:
    db.execute("UPDATE auth_attempts SET succeeded = true WHERE id = %s", (attempt_id,))
