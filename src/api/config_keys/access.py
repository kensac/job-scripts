"""Persisted access settings and their admin metadata."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, NonNegativeInt, PositiveInt, StringConstraints

from api.config_types import ConfigKey, by_key


def _credit_url(value: str) -> str:
    """Empty, or an absolute http(s) address. Anything else (a `javascript:`
    or `data:` link, a relative path) would be an href on a public page."""
    if value == "":
        return value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("takes an absolute http:// or https:// address, or nothing")
    return value


# Closed by default: the first account on an empty instance gets in
# anyway and becomes the administrator, who invites everyone else or
# opens signups here.
SIGNUPS_ENABLED = ConfigKey[bool](
    key="signups_enabled",
    label="Open signups",
    tier="basic",
    group="Sign-in",
    section="Access",
    default=False,
    value_type=bool,
    help="Whether brand-new people can create tracker accounts without an invite. Existing users, the internal and admin groups, and the first account on an empty instance get in either way.",
)

# Off once sign-in through a provider works, so every account answers to
# the provider's policies. Administrators keep their password (the sign-in
# page's ?direct=1), so a provider outage cannot lock the instance.
PASSWORD_LOGIN_ENABLED = ConfigKey[bool](
    key="password_login_enabled",
    label="Password sign-in",
    tier="basic",
    group="Sign-in",
    section="Access",
    default=True,
    value_type=bool,
    help="Whether people sign in with an email and password. Off, only the configured "
    "sign-in providers are offered, and only administrators may still use a password.",
)

# Ten wrong passwords an hour lets a person who forgot theirs try every
# variant they remember, and holds an online guess at one account to 240 a
# day. A judgment, not a measurement: there were no password sign-ins
# before this key.
LOGIN_FAILURES_PER_ACCOUNT_HOURLY = ConfigKey[int](
    key="login_failures_per_account_hourly",
    label="Wrong passwords allowed per account",
    group="Sign-in",
    unit="per_hour",
    section="Access",
    default=10,
    value_type=PositiveInt,
    help="How many wrong passwords one email may be given in an hour before sign-in "
    "with it is refused for the rest of the hour.",
)

# Every sign-in, signup and reset from one address, so a script cannot
# spread its guesses over many accounts. A household or office shares an
# address, hence ten accounts' worth.
AUTH_ATTEMPTS_PER_ADDRESS_HOURLY = ConfigKey[int](
    key="auth_attempts_per_address_hourly",
    label="Sign-in attempts allowed per address",
    group="Sign-in",
    unit="per_hour",
    section="Access",
    default=100,
    value_type=PositiveInt,
    help="How many sign-in, signup and reset attempts one network address may make in an hour.",
)

# A judgment: a month keeps a person signed in across the weeks a job
# search goes quiet, and a stolen cookie still dies on its own. Signing
# out, or an administrator, ends one sooner.
SESSION_DAYS = ConfigKey[int](
    key="session_days",
    label="Session length",
    group="Sign-in",
    unit="days",
    section="Access",
    default=30,
    value_type=PositiveInt,
    help="How many days a sign-in lasts before the person is asked to sign in again. "
    "Applies to sessions started after a change.",
)

# Off by default: the instance owns a person's groups, and the proxy's
# groups header or a provider's groups claim only gives a new account its
# first ones, so an administrator's edit is never undone by a sign-in. On
# is for a deployment whose identity provider is where groups are managed.
GROUPS_FOLLOW_IDENTITY_PROVIDER = ConfigKey[bool](
    key="groups_follow_identity_provider",
    label="Groups follow the identity provider",
    group="Sign-in",
    section="Access",
    default=False,
    value_type=bool,
    tier="advanced",
    help="Whether the trusted proxy's groups header and each sign-in provider's groups "
    "claim replace a person's groups at every request or sign-in. Off, they set a "
    "person's groups only when the account is created, and from then on groups change "
    "only on the admin users page. Either way, a provider's groups make a person an "
    "administrator only through its ADMIN_GROUP mapping.",
)

# A person without a password confirms deleting their account by typing
# their address, which anyone at an unlocked browser could do, so the
# sign-in must also be this recent. A judgment: long enough to sign in
# again through the provider and reach the settings page, short enough
# that a browser left signed in since yesterday does not qualify.
ACCOUNT_DELETION_SIGN_IN_MINUTES = ConfigKey[int](
    key="account_deletion_sign_in_minutes",
    label="Recent sign-in to delete an account",
    group="Sign-in",
    unit="minutes",
    section="Access",
    default=15,
    value_type=PositiveInt,
    tier="advanced",
    help="How recent a sign-in must be for a person without a password to delete "
    "their own account. Older, they are asked to sign in again first.",
)

# Open to every signed-in person: on an instance whose owner has set up a
# Google OAuth client, connecting is the point of it. Connecting is still
# offered only while that client is configured (api.routers.gmail). An
# owner whose client is in Google's testing mode (100 test users) narrows
# this to the groups those people are in.
GMAIL_CONNECT_GROUPS = ConfigKey[list[str]](
    key="gmail_connect_groups",
    label="Groups that may connect Gmail",
    tier="basic",
    group="Features",
    section="Access",
    default=["*"],
    value_type=list[str],
    kind="groups",
    help="Groups whose members may connect a Gmail mailbox, or * for everyone signed in. "
    "Connecting is offered only once a Google OAuth client is configured.",
)

# Every account may use the instance's own model keys out of the box,
# within this weekly cap per person, so a new account works without the
# administrator first putting it in a budgeted group. A judgment, not a
# measurement: a fifth of the internal tier's seed (api.budget.groups). Group
# budgets replace it for their members; the weekly dollar cap bounds the
# instance whatever it is.
DEFAULT_WEEKLY_TOKEN_BUDGET = ConfigKey[int](
    key="default_weekly_token_budget",
    label="Default weekly token budget",
    tier="basic",
    group="Features",
    unit="tokens",
    section="Access",
    default=1_000_000,
    value_type=NonNegativeInt,
    help="Tokens a week each person may spend on the instance's model keys when no group "
    "of theirs has a budget, on the models allowed to capped budgets. Zero gives such "
    "people no shared access: they add their own key, or an administrator puts them in "
    "a budgeted group.",
)

# Off on a new instance: nothing is served to the open web until its
# owner says so, and while it is off nobody reads a published board's
# list. Publishing a board stays its own choice either way.
PUBLIC_JOB_LISTS_ENABLED = ConfigKey[bool](
    key="public_job_lists_enabled",
    label="Public job lists",
    tier="basic",
    group="Public lists",
    section="Access",
    default=False,
    value_type=bool,
    help="Serve published managed boards to anyone without signing in, at "
    "/lists on the web app, with their anonymous feedback and report forms. Off, every public "
    "list route answers 404 PUBLIC_LISTS_OFF; boards still run, and a board stays "
    "published, so turning this on serves the published boards at once.",
)

# A judgment, not a measurement: nothing anonymous was accepted before
# this key, so there is no volume to derive it from. It bounds what a
# script can put in the inbox in an hour, across every list. Revisit it
# against the inbox's real hourly counts once there are some.
PUBLIC_FEEDBACK_HOURLY_LIMIT = ConfigKey[int](
    key="public_feedback_hourly_limit",
    label="Public feedback limit",
    group="Public lists",
    unit="per_hour",
    section="Access",
    default=60,
    value_type=NonNegativeInt,
    help="How many anonymous notes and posting reports the public job lists accept in any "
    "hour, across every list together. Past it, visitors are told to try again later and "
    "nothing is stored. Zero turns the forms off.",
)

# Who runs these lists, in the footer of every public page. Empty on a new
# instance: the product names nobody, and an instance that wants a credit
# says so here, at runtime, rather than in a value baked into a build.
PUBLIC_LISTS_CREDIT = ConfigKey[str](
    key="public_lists_credit",
    label="Public lists credit line",
    group="Public lists",
    section="Access",
    default="",
    value_type=Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)],
    help="A short line in the footer of the public job lists, such as who runs them. "
    "Shown only with public_lists_credit_url set, as a link to it. Empty shows nothing.",
)

PUBLIC_LISTS_CREDIT_URL = ConfigKey[str](
    key="public_lists_credit_url",
    label="Public lists credit link",
    group="Public lists",
    section="Access",
    default="",
    value_type=Annotated[str, AfterValidator(_credit_url)],
    help="Where public_lists_credit links, as an absolute http:// or https:// address. "
    "Empty shows no credit.",
)

CONFIG_KEYS = by_key(
    SIGNUPS_ENABLED,
    PASSWORD_LOGIN_ENABLED,
    LOGIN_FAILURES_PER_ACCOUNT_HOURLY,
    AUTH_ATTEMPTS_PER_ADDRESS_HOURLY,
    SESSION_DAYS,
    GROUPS_FOLLOW_IDENTITY_PROVIDER,
    ACCOUNT_DELETION_SIGN_IN_MINUTES,
    GMAIL_CONNECT_GROUPS,
    DEFAULT_WEEKLY_TOKEN_BUDGET,
    PUBLIC_JOB_LISTS_ENABLED,
    PUBLIC_FEEDBACK_HOURLY_LIMIT,
    PUBLIC_LISTS_CREDIT,
    PUBLIC_LISTS_CREDIT_URL,
)
