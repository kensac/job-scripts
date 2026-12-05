"""Accounts the API owns: sessions, and the identities a person signs in with.

`api.accounts.sessions` issues, resolves and revokes the `jt_session` cookie's
sessions. api.auth resolves a request to a person through it or through the
trusted proxy.
"""
