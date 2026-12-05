"""Sign-in attempt limits, per account and per address.

Every attempt is recorded in auth_attempts. A sign-in is refused before its
password is checked once the submitted email has failed
`login_failures_per_account_hourly` times in the last hour, or the address
has made `auth_attempts_per_address_hourly` attempts of any kind. Counting by
the submitted email, not by account, means the limit behaves the same whether
or not the email holds an account.
"""

from __future__ import annotations

from typing import Literal

from api import db
from api.problem import refuse

Kind = Literal["login", "signup", "password_change", "password_reset"]


def check(email: str, address: str) -> None:
    row = db.query_one(
        """
        SELECT
            (SELECT count(*) FROM auth_attempts
             WHERE email = %(email)s AND kind = 'login' AND NOT succeeded
               AND created_at > now() - interval '1 hour') AS email_failures,
            (SELECT count(*) FROM auth_attempts
             WHERE address = %(address)s AND created_at > now() - interval '1 hour')
               AS address_attempts
        """,
        {"email": email, "address": address},
    )
    assert row is not None
    if row["email_failures"] >= int(db.get_config("login_failures_per_account_hourly")) or row[
        "address_attempts"
    ] >= int(db.get_config("auth_attempts_per_address_hourly")):
        raise refuse(
            429,
            "TOO_MANY_ATTEMPTS",
            "too many attempts; wait an hour or reset the password",
            headers={"Retry-After": "3600"},
        )


def record(kind: Kind, email: str, address: str, *, succeeded: bool) -> None:
    db.execute(
        "INSERT INTO auth_attempts (kind, email, address, succeeded) VALUES (%s, %s, %s, %s)",
        (kind, email, address, succeeded),
    )
