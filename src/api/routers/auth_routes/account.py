"""Deleting one's own account (api.accounts.deletion).

The person confirms by typing the account's email address. An account with a
password also gives the password. One without a password (a provider's, or
the proxy's) has only the typed address, so its browser sign-in must also be
recent (`account_deletion_sign_in_minutes`): a browser left signed in is not
enough to delete it. A proxied request is signed in by the proxy in front for
that request, so it has no older sign-in to refuse. An access token cannot
delete an account: a device's credential does not end the account.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from api import db
from api.accounts import attempts, deletion, passwords, sessions
from api.auth import require_user
from api.config_keys.access import ACCOUNT_DELETION_SIGN_IN_MINUTES
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.auth_routes.shapes import address

router = APIRouter()


class DeleteAccountBody(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(default="", max_length=passwords.MAX_LENGTH)


class AccountDeleted(BaseModel):
    """The account is unusable from now on, and a worker is deleting it.
    `already` is true when an earlier request had asked for that."""

    already: bool
    # The person's queued and running tasks that were stopped.
    cancelled_tasks: int


def _confirm_password(request: Request, identity: dict, password: str) -> None:
    # Counted with password changes: both check a signed-in person's
    # password, and a session must not become a way around the limit on
    # guessing it (api.accounts.attempts).
    attempt = attempts.begin("password_change", identity["subject"], address(request))
    if not passwords.verify(identity["password_hash"], password):
        raise refuse(401, "INVALID_CREDENTIALS", "the password is wrong")
    attempts.succeeded(attempt)


def _confirm_recent_sign_in(request: Request) -> None:
    current: sessions.SessionUser | None = getattr(request.state, "session", None)
    if current is None:
        return
    minutes = ACCOUNT_DELETION_SIGN_IN_MINUTES.read()
    row = db.query_one(
        "SELECT created_at > now() - make_interval(mins => %s) AS recent "
        "FROM user_sessions WHERE id = %s",
        (minutes, current.session_id),
    )
    if not (row and row["recent"]):
        raise refuse(
            403,
            "SIGN_IN_AGAIN",
            f"sign in again, then delete the account within {minutes} minutes",
            minutes=minutes,
        )


@router.post("/auth/account/delete", status_code=202)
def delete_account(
    body: DeleteAccountBody,
    request: Request,
    response: Response,
    user: AuthedUser = Depends(require_user),
) -> AccountDeleted:
    """Delete the caller's account and everything that is theirs, and sign
    this browser out. Every other session and access token of theirs stops
    working at once; the rows are deleted by a worker after this answers."""
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "delete the account from a signed-in browser")
    if not user.email or body.email.strip().lower() != user.email.strip().lower():
        raise refuse(
            400, "CONFIRMATION_MISMATCH", "type the email address of this account to confirm"
        )
    identity = db.query_one(
        "SELECT subject, password_hash FROM user_identities "
        "WHERE user_id = %s AND kind = 'password'",
        (user.id,),
    )
    if identity is not None:
        _confirm_password(request, identity, body.password)
    else:
        _confirm_recent_sign_in(request)
    try:
        deleted = deletion.request(user.id, actor_user_id=user.id)
    except deletion.LastAdmin:
        raise refuse(
            409,
            "LAST_ADMIN",
            "the instance must keep an administrator: make someone else one first",
        ) from None
    except deletion.NoSponsor:
        raise refuse(
            409, "BOARDS_NEED_SPONSOR", "no administrator remains to take over your boards"
        ) from None
    except deletion.NotFound:
        raise refuse(404, "NOT_FOUND", "the account is already gone") from None
    sessions.clear_cookie(response)
    return AccountDeleted(already=deleted.already, cancelled_tasks=deleted.cancelled_tasks)
