"""The people on the instance: creating an account, the first-run
administrator, the person a trusted proxy forwards, and their groups.

The first account on an empty instance gets in whatever the signup setting
says and is put in the admin group (`api.identity.GRANTED_ADMIN_GROUP`).
Every creation takes one transaction-scoped advisory lock and decides
"empty" under it, so of two first signups at the same moment exactly one
sees no users and becomes the administrator.

A proxied person's row is provisioned on their first request (api.auth
decides whether they may have one); after that the instance owns their
groups and an administrator edits them here, unless
`groups_follow_identity_provider` is on.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from typing import Literal

from api import db, identity, metrics
from api.accounts import invites, passwords
from api.config_keys.access import GROUPS_FOLLOW_IDENTITY_PROVIDER
from api.identity import GRANTED_ADMIN_GROUP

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


class UnknownUser(LookupError):
    pass


class AmbiguousEmail(LookupError):
    """More than one account holds the email. `users.email` is not unique,
    so an email names a person only when exactly one account has it."""


class LastAdmin(Exception):
    """The change would leave the instance with no administrator."""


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


@dataclass(frozen=True)
class Proxied:
    id: int
    sub: str
    email: str
    name: str
    groups: list[str]


def instance_is_empty() -> bool:
    return db.query_one("SELECT NOT EXISTS (SELECT 1 FROM users) AS empty") == {"empty": True}


def find(person: str) -> int:
    """The id of the account `person` names, for a command run from a shell:
    a numeric id, or an email without regard to case. Raises UnknownUser
    when no account matches and AmbiguousEmail when several hold the email.
    An account whose deletion has begun is not found, since nothing more
    should be written for it."""
    person = person.strip()
    if person.isdecimal():
        rows = db.query(
            "SELECT id FROM users WHERE id = %s AND deleting_at IS NULL", (int(person),)
        )
    else:
        rows = db.query(
            "SELECT id FROM users WHERE lower(email) = lower(%s) AND deleting_at IS NULL "
            "ORDER BY id",
            (person,),
        )
    if not rows:
        raise UnknownUser(f"no account has the id or email {person!r}")
    if len(rows) > 1:
        ids = [r["id"] for r in rows]
        raise AmbiguousEmail(f"{len(ids)} accounts have the email {person!r} (ids {ids})")
    return rows[0]["id"]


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
    is consumed with the creation. The invite must be for `email`, and
    verifies it when it was mailed there. `sub` is the person's
    public id, random unless the caller has a subject the trusted proxy also
    forwards."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_ACCOUNT_CREATION_LOCK,))
        first = instance_is_empty()
        claimed = None
        if invite and not first and not admitted:
            claimed = invites.claim(invite, email=email)
            if claimed is None:
                raise InviteInvalid
        if not first and not admitted and claimed is None:
            raise SignupsClosed
        email_verified = identity.email_verified or (claimed is not None and claimed.verifies_email)
        taken = db.query_one(
            "SELECT 1 AS taken FROM user_identities "
            "WHERE kind = %s AND issuer = %s AND subject = %s",
            (identity.kind, identity.issuer, identity.subject),
        )
        if taken:
            raise IdentityTaken
        if first:
            groups = sorted({*groups, GRANTED_ADMIN_GROUP})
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


def provision_proxied(*, sub: str, email: str, name: str, groups: list[str]) -> Proxied:
    """The person the trusted proxy forwards as `sub`, created on their first
    request and refreshed on every one. The caller has already decided they
    may have a row (api.auth).

    The proxy identity is written with the row and kept on every request: a
    conflicting insert writes nothing, and a row an older image created
    without one gains it on the person's next request. `groups` are the new
    row's; an existing row keeps its own unless the identity provider owns
    them (groups_follow_identity_provider)."""
    row = db.query_one(
        """
        WITH u AS (
            INSERT INTO users (sub, email, name, groups)
            VALUES (%(sub)s, %(email)s, %(name)s, %(groups)s)
            ON CONFLICT (sub) DO UPDATE SET
                email = COALESCE(NULLIF(EXCLUDED.email, ''), users.email),
                name = COALESCE(NULLIF(EXCLUDED.name, ''), users.name),
                groups = CASE WHEN %(sync)s THEN EXCLUDED.groups ELSE users.groups END,
                last_seen_at = now()
            RETURNING id, sub, email, name, groups, (xmax = 0) AS is_new
        ), identity AS (
            INSERT INTO user_identities (user_id, kind, issuer, subject)
            SELECT id, 'proxy', '', sub FROM u
            ON CONFLICT (kind, issuer, subject) DO NOTHING
        )
        SELECT * FROM u
        """,
        {
            "sub": sub,
            "email": email,
            "name": name,
            "groups": groups,
            "sync": GROUPS_FOLLOW_IDENTITY_PROVIDER.read(),
        },
    )
    assert row is not None
    if row["is_new"]:
        # Loud on purpose: a new user appearing is either a real signup or a
        # bug in whatever forwarded the identity, and both are worth seeing.
        metrics.USERS_PROVISIONED.inc()
        logger.warning(
            "provisioned new user id=%s email=%s groups=%s",
            row["id"],
            row["email"],
            groups,
        )
    return Proxied(
        id=row["id"],
        sub=row["sub"],
        email=row["email"] or "",
        name=row["name"] or "",
        groups=row["groups"] or [],
    )


def set_groups(user_id: int, groups: list[str]) -> None:
    """Store `groups` for a person, as an administrator's edit. Raises
    UnknownUser, or LastAdmin when the person is an administrator and no
    other remains, and changes nothing. Under the membership lock
    (api.identity.MEMBERSHIP_LOCK), so two administrators demoting each other
    at once cannot both pass that check."""
    admin = sorted(identity.ADMIN_GROUPS)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(%s)", (identity.MEMBERSHIP_LOCK,))
        before = db.query_one("SELECT groups FROM users WHERE id = %s FOR UPDATE", (user_id,))
        if before is None:
            raise UnknownUser(user_id)
        db.execute("UPDATE users SET groups = %s WHERE id = %s", (groups, user_id))
        remaining = db.query_one(
            "SELECT EXISTS (SELECT 1 FROM users WHERE groups && %s AND deleting_at IS NULL) AS any",
            (admin,),
        )
        if identity.is_admin(before["groups"] or []) and not (remaining and remaining["any"]):
            raise LastAdmin
