"""Which groups are administrators, and which are the internal tier.

A leaf module, so the startup seeds (api.db, api.config_keys) can name the
groups without importing api.auth, which imports both.

Both are configuration of the instance, never literals: a proxied deployment
names the groups its identity provider sends, and an instance with built-in
accounts uses the admin group the first account is given.

- `JOBTRACKER_ADMIN_GROUPS`: membership in any of them is the admin test.
  Unset, or set to nothing, it is `jobtracker-admins`. The first account on
  an empty instance is put in `GRANTED_ADMIN_GROUP` (api.accounts.users). An
  instance needs at least one admin group, so there is no way to configure
  none.
- `JOBTRACKER_INTERNAL_GROUPS`: groups that get in while signups are closed
  and are seeded a weekly budget on the shared key. Unset, there are none.
"""

from __future__ import annotations

from core.env import env_list

ADMIN_GROUPS = frozenset(env_list("JOBTRACKER_ADMIN_GROUPS") or ["jobtracker-admins"])

# The one group an account is put in when the instance makes it an admin.
GRANTED_ADMIN_GROUP = min(ADMIN_GROUPS)

INTERNAL_GROUPS = frozenset(env_list("JOBTRACKER_INTERNAL_GROUPS"))

# Held by every change that can leave the instance without an administrator
# (a group edit, an account's deletion), so two administrators demoting or
# deleting each other at once cannot both pass the check that one remains.
# Any constant every side agrees on; this one is used for nothing else.
MEMBERSHIP_LOCK = 7_301_446_118_920_355
