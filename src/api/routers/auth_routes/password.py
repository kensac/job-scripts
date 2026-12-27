"""Email and password accounts: signup, sign-in, changing and resetting the
password, and verifying the address.

A failed sign-in answers the same whether or not the email holds an account,
after the same argon2 work (api.accounts.passwords). Signup cannot hide that
an address is taken unless it can mail its owner instead, so with mail it
answers "check your email" either way, and without mail it says so.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field

from api import auth, db, outbound_mail
from api.accounts import attempts, mail_links, passwords, reset_password, sessions
from api.accounts import users as accounts
from api.auth import require_user
from api.config_keys.access import PASSWORD_LOGIN_ENABLED, SIGNUPS_ENABLED
from api.identity import AuthedUser, is_admin
from api.models import Ok
from api.problem import SIGN_IN_REFUSALS, refuse
from api.routers.auth_routes.shapes import CurrentSession, address, start_session

router = APIRouter()
logger = logging.getLogger(__name__)

_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


NewPassword = Annotated[
    str, Field(min_length=passwords.MIN_LENGTH, max_length=passwords.MAX_LENGTH)
]


class SignupBody(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=_EMAIL)
    password: NewPassword
    name: str = Field(default="", max_length=200)
    # A built-in invitation's token (api.accounts.invites), from the link's
    # `?invite=`. It admits this address while signups are closed.
    invite: str | None = Field(default=None, min_length=1, max_length=200)


class LoginBody(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=passwords.MAX_LENGTH)


class PasswordChangeBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=passwords.MAX_LENGTH)
    new_password: NewPassword


class EmailBody(BaseModel):
    email: str = Field(min_length=1, max_length=320)


class ResetConfirmBody(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    new_password: NewPassword


class VerifyBody(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class SignupResult(BaseModel):
    """`signed_in`: the account exists and this browser is signed in to it
    (`session` holds who). `verify_email`: a link went to the address, and
    the account, if one was made, works once it is followed. The second is
    also the answer when the address already had an account, whose owner was
    mailed instead."""

    status: Literal["signed_in", "verify_email"]
    session: CurrentSession | None


def _normal(email: str) -> str:
    return email.strip().lower()


def _password_identity(email: str) -> dict | None:
    return db.query_one(
        # Awaiting verification: a link was mailed and none was followed. An
        # account made while the instance could not send mail was never asked
        # to verify, and turning mail on later does not lock it out.
        "SELECT i.id, i.user_id, i.password_hash, "
        "i.email_verified_at IS NULL AND EXISTS (SELECT 1 FROM account_tokens t "
        "WHERE t.identity_id = i.id AND t.purpose = 'verify') AS awaiting_verification "
        "FROM user_identities i WHERE kind = 'password' AND issuer = '' AND subject = %s",
        (email,),
    )


def _mail_link(
    email: str,
    identity_id: int,
    purpose: mail_links.Purpose,
    send: Callable[[str, str], None],
) -> None:
    """Issue a link and mail it once the response is sent, for a route that
    answers the same whether or not the address has an account. Sent within
    the request, the relay's round trip would slow only the answer for an
    address that has one, and a relay failure would turn only that answer
    into a 500."""
    try:
        send(email, mail_links.issue(identity_id, purpose))
    except Exception:
        logger.exception("mailing a %s link failed", purpose)


def _require_password_sign_in(user_id: int) -> None:
    """Refuse a password sign-in while `password_login_enabled` is off,
    unless the person is an administrator, who keeps it so a provider outage
    cannot lock the instance."""
    if PASSWORD_LOGIN_ENABLED.read():
        return
    row = db.query_one("SELECT groups FROM users WHERE id = %s", (user_id,))
    if row is None or not is_admin(row["groups"]):
        raise refuse(
            403, "PASSWORD_LOGIN_DISABLED", "sign in through this instance's sign-in provider"
        )


@router.post("/auth/signup", responses=SIGN_IN_REFUSALS)
def signup(body: SignupBody, request: Request, response: Response) -> SignupResult:
    auth.refuse_cross_site(request)
    if not PASSWORD_LOGIN_ENABLED.read() and not accounts.instance_is_empty():
        raise refuse(
            403, "PASSWORD_LOGIN_DISABLED", "sign up through this instance's sign-in provider"
        )
    email = _normal(body.email)
    where = address(request)
    attempt = attempts.begin("signup", email, where)
    mailing = mail_links.available()
    try:
        created = accounts.create(
            email=email,
            name=body.name.strip(),
            groups=[],
            identity=accounts.NewIdentity(
                kind="password",
                subject=email,
                password_hash=passwords.hash_password(body.password),
            ),
            admitted=SIGNUPS_ENABLED.read(),
            invite=body.invite,
        )
    except accounts.SignupsClosed:
        raise refuse(403, "SIGNUPS_DISABLED", "new signups are by invite only") from None
    except accounts.InviteInvalid:
        raise refuse(
            403,
            "INVITE_INVALID",
            "this invitation is used, expired, revoked, or for another address",
        ) from None
    except accounts.IdentityTaken:
        if not mailing:
            raise refuse(409, "EMAIL_TAKEN", "an account already uses this email") from None
        existing = _password_identity(email)
        if existing is not None:
            outbound_mail.send_signup_attempt_notice(
                email, mail_links.issue(existing["id"], "reset")
            )
        return SignupResult(status="verify_email", session=None)
    attempts.succeeded(attempt)
    if mailing and not created.first and not created.email_verified:
        outbound_mail.send_email_verification(
            email, mail_links.issue(created.identity_id, "verify")
        )
        return SignupResult(status="verify_email", session=None)
    if mailing:
        # The administrator of a fresh instance is signed straight in: there
        # is nobody yet to protect an address from, and a relay that turns out
        # to be wrong would otherwise lock them out of the instance they run.
        # (An invited address is too; the invite already verified it.)
        passwords.verify_address(created.identity_id)
    return SignupResult(
        status="signed_in", session=start_session(request, response, created.user_id)
    )


@router.post("/auth/login", responses=SIGN_IN_REFUSALS)
def login(body: LoginBody, request: Request, response: Response) -> CurrentSession:
    auth.refuse_cross_site(request)
    email = _normal(body.email)
    where = address(request)
    attempt = attempts.begin("login", email, where)
    identity = _password_identity(email)
    ok = passwords.verify(identity["password_hash"] if identity else None, body.password)
    if not ok or identity is None:
        raise refuse(401, "INVALID_CREDENTIALS", "email or password is wrong")
    attempts.succeeded(attempt)
    _require_password_sign_in(identity["user_id"])
    if identity["awaiting_verification"]:
        raise refuse(403, "EMAIL_UNVERIFIED", "follow the link mailed to this address first")
    with db.transaction():
        # The lock is held until the session exists: a password replaced since
        # it was checked refuses this sign-in, and one replaced later finds
        # this session and ends it (api.accounts.passwords.replace).
        held = db.query_one(
            "SELECT password_hash FROM user_identities WHERE id = %s FOR UPDATE",
            (identity["id"],),
        )
        if held is None or held["password_hash"] != identity["password_hash"]:
            raise refuse(401, "INVALID_CREDENTIALS", "email or password is wrong")
        passwords.record_sign_in(identity["id"], identity["password_hash"], body.password)
        return start_session(request, response, identity["user_id"])


@router.post("/auth/password", responses=SIGN_IN_REFUSALS)
def change_password(
    body: PasswordChangeBody, request: Request, user: AuthedUser = Depends(require_user)
) -> Ok:
    """Change the signed-in person's password. Every other session of theirs
    ends, and every access token, so a change made because the password
    leaked shuts the leak. A token cannot change it: that would turn a
    device's credential into the account's."""
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "change the password from a signed-in browser")
    identity = db.query_one(
        "SELECT id, subject, password_hash FROM user_identities "
        "WHERE user_id = %s AND kind = 'password'",
        (user.id,),
    )
    if identity is None:
        raise refuse(409, "NO_PASSWORD", "this account signs in without a password")
    where = address(request)
    attempt = attempts.begin("password_change", identity["subject"], where)
    if not passwords.verify(identity["password_hash"], body.current_password):
        raise refuse(401, "INVALID_CREDENTIALS", "the current password is wrong")
    attempts.succeeded(attempt)
    current: sessions.SessionUser | None = getattr(request.state, "session", None)
    passwords.replace(
        identity["id"],
        passwords.hash_password(body.new_password),
        keep_session_id=current.session_id if current else None,
        reset=False,
    )
    return Ok()


@router.post("/auth/password-reset", status_code=202, responses=SIGN_IN_REFUSALS)
def request_password_reset(body: EmailBody, request: Request, background: BackgroundTasks) -> Ok:
    """Mail a reset link if the address has a password account. Answers the
    same either way. Without mail there is no way to prove the address, and
    this says how an administrator resets the password instead
    (api.accounts.reset_password)."""
    if not mail_links.available():
        raise refuse(
            503,
            "MAIL_NOT_CONFIGURED",
            "this instance cannot send mail, so an administrator resets the password: "
            f"`{reset_password.COMMAND}` on the instance's host, or "
            "POST /v1/admin/users/{user_id}/password",
        )
    auth.refuse_cross_site(request)
    email = _normal(body.email)
    where = address(request)
    attempts.succeeded(attempts.begin("password_reset", email, where))
    identity = _password_identity(email)
    if identity is not None:
        background.add_task(
            _mail_link, email, identity["id"], "reset", outbound_mail.send_password_reset
        )
    return Ok()


@router.post("/auth/password-reset/confirm", responses=SIGN_IN_REFUSALS)
def confirm_password_reset(body: ResetConfirmBody, request: Request) -> Ok:
    """Set a new password from a mailed link. Following the link proves the
    address, every session of the account ends, and earlier failed sign-ins
    stop counting toward its limit (api.accounts.attempts)."""
    auth.refuse_cross_site(request)
    hashed = passwords.hash_password(body.new_password)
    with db.transaction():
        identity_id = mail_links.redeem(body.token, "reset")
        if identity_id is None:
            raise refuse(400, "LINK_INVALID", "this link has expired or was already used")
        passwords.replace(identity_id, hashed, keep_session_id=None, reset=True)
    return Ok()


@router.post("/auth/verify-email/resend", status_code=202, responses=SIGN_IN_REFUSALS)
def resend_verification(body: EmailBody, request: Request, background: BackgroundTasks) -> Ok:
    """Mail a fresh verification link to an account still awaiting one.
    Answers the same whether or not there is such an account."""
    if not mail_links.available():
        raise refuse(503, "MAIL_NOT_CONFIGURED", "this instance cannot send mail")
    auth.refuse_cross_site(request)
    email = _normal(body.email)
    attempts.succeeded(attempts.begin("password_reset", email, address(request)))
    identity = _password_identity(email)
    if identity is not None and identity["awaiting_verification"]:
        background.add_task(
            _mail_link, email, identity["id"], "verify", outbound_mail.send_email_verification
        )
    return Ok()


@router.post("/auth/verify-email", responses=SIGN_IN_REFUSALS)
def verify_email(body: VerifyBody, request: Request, response: Response) -> CurrentSession:
    """Confirm an address from a mailed link, and sign in on this browser."""
    auth.refuse_cross_site(request)
    identity_id = mail_links.redeem(body.token, "verify")
    if identity_id is None:
        raise refuse(400, "LINK_INVALID", "this link has expired or was already used")
    user_id = passwords.verify_address(identity_id)
    _require_password_sign_in(user_id)
    return start_session(request, response, user_id)
