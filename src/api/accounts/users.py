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
from api.accounts import invites, passwords

logger = logging.getLogger(__name__)

# Any constant both sides agree on; this one is used for nothing else.
_ACCOUNT_CREATION_LOCK = 5_218_830_014_662_917


class SignupsClosed(Exception):
    pass


class IdentityTaken(Exception):
    pass


class InviteInvalid(Exception):
    """An invite was offered and was the only way in, but it is used,
    revoked, expired, unknown, or for another address."""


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
    # The address is known to reach the person: the provider or an invite
    # mailed to it said so.
    email_verified: bool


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
    invite: str | None = None,
) -> Created:
    """A new person with one identity. `admitted` says whether they may join
    when the instance is not empty (signups open, or a group that always gets
    in); otherwise `invite`, a built-in invitation's token, lets them in and
    is consumed with the creation. A password account's invite must be for
    its own address, which the invite then verifies. `sub` is the person's
    public id, random unless the caller has a subject the trusted proxy also
    forwards."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_ACCOUNT_CREATION_LOCK,))
        first = instance_is_empty()
        claimed = None
        if invite and not first and not admitted:
            claimed = invites.claim(
                invite, email=identity.subject if identity.kind == "password" else None
            )
            if claimed is None:
                raise InviteInvalid
        if not first and not admitted and claimed is None:
            raise SignupsClosed
        email_verified = identity.email_verified or (claimed is not None and claimed.email == email)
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
                email_verified,
            ),
        )
        assert row is not None
        if claimed is not None:
            invites.record_use(claimed.id, user["id"])
    metrics.USERS_PROVISIONED.inc()
    logger.warning(
        "created account id=%s kind=%s first=%s groups=%s",
        user["id"],
        identity.kind,
        first,
        groups,
    )
    return Created(
        user_id=user["id"], identity_id=row["id"], first=first, email_verified=email_verified
    )


def seed_admin_from_env() -> None:
    """An unattended install's first administrator: `JOBTRACKER_ADMIN_EMAIL`
    with `JOBTRACKER_ADMIN_PASSWORD`, which like every secret may be given as
    a file through `JOBTRACKER_ADMIN_PASSWORD_FILE` (core.secret_env). Only on
    an empty instance; once anyone exists this does nothing, so the variables
    can stay set. A misconfiguration stops the start rather than leaving an
    instance nobody can administer."""
    email = os.environ.get("JOBTRACKER_ADMIN_EMAIL", "").strip().lower()
    if not email or not instance_is_empty():
        return
    password = os.environ.get("JOBTRACKER_ADMIN_PASSWORD", "")
    if len(password) < passwords.MIN_LENGTH:
        raise RuntimeError(
            "JOBTRACKER_ADMIN_EMAIL is set, and JOBTRACKER_ADMIN_PASSWORD is unset or under "
            f"{passwords.MIN_LENGTH} characters"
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
