"""Which groups are administrators, and which are the internal tier.

A leaf module, so the startup seeds (api.db, api.config_keys) can name the
groups without importing api.auth, which imports both.

Both are configuration of the instance, never literals: a proxied deployment
names the groups its identity provider sends.

- `JOBTRACKER_ADMIN_GROUPS`: membership in any of them is the admin test.
  Unset, or set to nothing, it is `jobtracker-admins`. An instance needs at
  least one admin group, so there is no way to configure none.
- `JOBTRACKER_INTERNAL_GROUPS`: groups that get in while signups are closed
  and are seeded a weekly budget on the shared key. Unset, there are none.
"""

from __future__ import annotations

from core.env import env_list

ADMIN_GROUPS = frozenset(env_list("JOBTRACKER_ADMIN_GROUPS") or ["jobtracker-admins"])

INTERNAL_GROUPS = frozenset(env_list("JOBTRACKER_INTERNAL_GROUPS"))
