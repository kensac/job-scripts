"""How a person can sign in to this instance, for the sign-in page to draw."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from api import db
from api.accounts import mail_links
from api.accounts import users as accounts

router = APIRouter()


class PasswordSignIn(BaseModel):
    """`signup_open`: anyone may create an account (otherwise an invite is
    needed). `email_verification` and `password_reset` are false when the
    instance cannot send mail: accounts are then active at once, and a
    forgotten password is reset by an administrator."""

    signup_open: bool
    email_verification: bool
    password_reset: bool


class SignInMethods(BaseModel):
    """`first_run`: the instance has no account yet, and the next one made
    becomes its administrator."""

    first_run: bool
    password: PasswordSignIn


@router.get("/auth/providers")
def providers() -> SignInMethods:
    mailing = mail_links.available()
    return SignInMethods(
        first_run=accounts.instance_is_empty(),
        password=PasswordSignIn(
            signup_open=bool(db.get_config("signups_enabled")),
            email_verification=mailing,
            password_reset=mailing,
        ),
    )
