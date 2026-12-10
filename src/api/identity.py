"""Who is calling, as a value, and which groups administer the instance.

`AuthedUser` is the person a request resolved to. api.auth turns a request
into one; every context that asks who is calling, or whether they may
administer, reads it from here. So this module imports nothing of the API
and no web framework: the worker and the startup seeds read it too.

The groups are configuration of the instance, never literals: a proxied
deployment names the groups its identity provider sends, and an instance
with built-in accounts uses the admin group the first account is given.

- `JOBTRACKER_ADMIN_GROUPS`: membership in any of them is the admin test.
  Unset, or set to nothing, it is `jobtracker-admins`. The first account on
  an empty instance is put in `GRANTED_ADMIN_GROUP` (api.accounts.users). An
  instance needs at least one admin group, so there is no way to configure
  none.
- `JOBTRACKER_INTERNAL_GROUPS`: groups that get in while signups are closed
  and are seeded a weekly budget on the shared key. Unset, there are none.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.env import env_list

# Read as a module global by `is_admin`, so a test can replace them.
ADMIN_GROUPS = frozenset(env_list("JOBTRACKER_ADMIN_GROUPS") or ["jobtracker-admins"])

# The one group an account is put in when the instance makes it an admin.
GRANTED_ADMIN_GROUP = min(ADMIN_GROUPS)

INTERNAL_GROUPS = frozenset(env_list("JOBTRACKER_INTERNAL_GROUPS"))

# Held by every change that can leave the instance without an administrator
# (a group edit, an account's deletion), so two administrators demoting or
# deleting each other at once cannot both pass the check that one remains.
# Any constant every side agrees on; this one is used for nothing else.
MEMBERSHIP_LOCK = 7_301_446_118_920_355


@dataclass
class AuthedUser:
    id: int
    sub: str
    email: str
    name: str
    groups: list[str]
    # How the request proved who it is. A personal access token is a
    # device's credential: it may not administer or mint more tokens.
    via: Literal["proxy", "session", "token"] = "proxy"
    # The access token that authenticated the request, when via is "token".
    token_id: int | None = None


def is_admin(groups: list[str] | None) -> bool:
    """The one admin test. `require_admin` gates routes with it; anything
    else that asks "is this person an admin" calls this."""
    return not ADMIN_GROUPS.isdisjoint(groups or ())


def administers(user: AuthedUser) -> bool:
    """Whether this request may act as an administrator: the person is in an
    admin group and did not authenticate with a personal access token."""
    return user.via != "token" and is_admin(user.groups)


def may_enter_while_closed(groups: list[str] | None) -> bool:
    """Whether these groups get an account while signups are closed."""
    return is_admin(groups) or not INTERNAL_GROUPS.isdisjoint(groups or ())
