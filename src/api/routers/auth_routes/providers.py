"""How a person can sign in to this instance, for the sign-in page to draw."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from api.accounts import mail_links
from api.accounts import users as accounts
from api.config import legacy_get_config
from api.routers.auth_routes import oidc as oidc_routes

router = APIRouter()


class PasswordSignIn(BaseModel):
    """`enabled`: password sign-in is offered (administrators keep it either
    way, through the sign-in page's direct form). `signup_open`: anyone may create an account (otherwise an invite is
    needed). `email_verification` and `password_reset` are false when the
    instance cannot send mail: accounts are then active at once, and a
    forgotten password is reset by an administrator."""

    enabled: bool
    signup_open: bool
    email_verification: bool
    password_reset: bool


class ProviderSignIn(BaseModel):
    """A configured OpenID Connect provider. The sign-in button navigates to
    `start_path` (relative to the API) with `?return_to=/path`."""

    id: str
    name: str
    start_path: str


class SignInMethods(BaseModel):
    """`first_run`: the instance has no account yet, and the next one made
    becomes its administrator. `auto_redirect`: the one provider the sign-in
    page goes straight to, when password sign-in is off; `?direct=1` on the
    page shows the form instead, for an administrator."""

    first_run: bool
    password: PasswordSignIn
    providers: list[ProviderSignIn]
    auto_redirect: str | None


@router.get("/auth/providers")
def providers() -> SignInMethods:
    mailing = mail_links.available()
    first_run = accounts.instance_is_empty()
    passwords_on = bool(legacy_get_config("password_login_enabled")) or first_run
    listed = [
        ProviderSignIn(id=p.id, name=p.name, start_path=f"/v1/auth/oidc/{p.id}/start")
        for p in oidc_routes.offered().values()
    ]
    return SignInMethods(
        first_run=first_run,
        password=PasswordSignIn(
            enabled=passwords_on,
            signup_open=bool(legacy_get_config("signups_enabled")),
            email_verification=mailing,
            password_reset=mailing,
        ),
        providers=listed,
        auto_redirect=listed[0].id if len(listed) == 1 and not passwords_on else None,
    )
