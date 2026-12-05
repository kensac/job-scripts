"""Creating an account through /v1/auth, and the first-run administrator.

The first account on an empty instance gets in whatever the signup setting
says and is put in the admin group (`api.admin_groups.GRANTED_ADMIN_GROUP`).
Every creation takes one transaction-scoped advisory lock and decides
"empty" under it, so of two first signups at the same moment exactly one
sees no users and becomes the administrator.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from typing import Literal

from api import admin_groups, db, metrics
from api.accounts import passwords

logger = logging.getLogger(__name__)

# Any constant both sides agree on; this one is used for nothing else.
_ACCOUNT_CREATION_LOCK = 5_218_830_014_662_917


class SignupsClosed(Exception):
    pass


class IdentityTaken(Exception):
    pass


@dataclass(frozen=True)
class NewIdentity:
    kind: Literal["password", "oidc"]
    subject: str
    issuer: str = ""
    password_hash: str | None = None
    email_verified: bool = False


@dataclass(frozen=True)
class Created:
    user_id: int
    identity_id: int
    first: bool


def instance_is_empty() -> bool:
    return db.query_one("SELECT NOT EXISTS (SELECT 1 FROM users) AS empty") == {"empty": True}


def create(
    *,
    email: str,
    name: str,
    groups: list[str],
    identity: NewIdentity,
    admitted: bool,
    sub: str | None = None,
) -> Created:
    """A new person with one identity. `admitted` says whether they may join
    when the instance is not empty (signups open, an invite, or a group that
    always gets in). `sub` is the person's public id, random unless the
    caller has a subject the trusted proxy also forwards."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_ACCOUNT_CREATION_LOCK,))
        first = instance_is_empty()
        if not first and not admitted:
            raise SignupsClosed
        taken = db.query_one(
            "SELECT 1 AS taken FROM user_identities "
            "WHERE kind = %s AND issuer = %s AND subject = %s",
            (identity.kind, identity.issuer, identity.subject),
        )
        if taken:
            raise IdentityTaken
        if first:
            groups = sorted({*groups, admin_groups.GRANTED_ADMIN_GROUP})
        user = db.query_one(
            "INSERT INTO users (sub, email, name, groups) VALUES (%s, %s, %s, %s) RETURNING id",
            (sub or uuid.uuid4().hex, email, name, groups),
        )
        assert user is not None
        row = db.query_one(
            "INSERT INTO user_identities "
            "(user_id, kind, issuer, subject, password_hash, email_verified_at) "
            "VALUES (%s, %s, %s, %s, %s, CASE WHEN %s THEN now() END) RETURNING id",
            (
                user["id"],
                identity.kind,
                identity.issuer,
                identity.subject,
                identity.password_hash,
                identity.email_verified,
            ),
        )
        assert row is not None
    metrics.USERS_PROVISIONED.inc()
    logger.warning(
        "created account id=%s kind=%s first=%s groups=%s",
        user["id"],
        identity.kind,
        first,
        groups,
    )
    return Created(user_id=user["id"], identity_id=row["id"], first=first)


def seed_admin_from_env() -> None:
    """An unattended install's first administrator: `JOBTRACKER_ADMIN_EMAIL`
    with the password in the file `JOBTRACKER_ADMIN_PASSWORD_FILE` names (a
    mounted secret, so the password is never in the environment). Only on an
    empty instance; once anyone exists this does nothing, so the variables
    can stay set. A misconfiguration stops the start rather than leaving an
    instance nobody can administer."""
    email = os.environ.get("JOBTRACKER_ADMIN_EMAIL", "").strip().lower()
    if not email or not instance_is_empty():
        return
    path = os.environ.get("JOBTRACKER_ADMIN_PASSWORD_FILE", "")
    if not path:
        raise RuntimeError("JOBTRACKER_ADMIN_EMAIL is set without JOBTRACKER_ADMIN_PASSWORD_FILE")
    with open(path, encoding="utf-8") as f:
        password = f.read().strip()
    if len(password) < passwords.MIN_LENGTH:
        raise RuntimeError(
            f"the password in JOBTRACKER_ADMIN_PASSWORD_FILE is under {passwords.MIN_LENGTH} characters"
        )
    try:
        create(
            email=email,
            name="",
            groups=[],
            identity=NewIdentity(
                kind="password",
                subject=email,
                password_hash=passwords.hash_password(password),
                email_verified=True,
            ),
            admitted=False,
        )
    except SignupsClosed:
        # Another process seeded or someone signed up between the check and
        # the lock: the instance has its first account.
        return
