"""Accounts the API owns: the people on the instance, the identities they
sign in with, and their sessions. Every write to `users` and
`user_identities` is made in this package (and by the development seed,
api.devseed).

- `users`: creating an account, the first-run administrator, the person a
  trusted proxy forwards, and the groups an administrator stores.
- `passwords`: hashing, and every write to a password identity.
- `federation` and `oidc`: who an OpenID Connect sign-in is, and the
  providers it goes through.
- `identities`: removing a way to sign in, keeping the last usable one.
- `sessions` and `access_tokens`: the `jt_session` cookie's sessions and
  personal access tokens. api.auth resolves a request to a person through
  them or through the trusted proxy.
- `invites`, `mail_links`, `attempts`, `reset_password`: invitations, mailed
  links, the limits on guessing, and an administrator's password reset.
- `deletion`: removing a person's rows from every table.
"""
