"""Browser sessions: an opaque token in the `jt_session` cookie.

The cookie holds 32 random bytes; the table holds their sha256, so a read of
the table cannot sign anybody in. A session lives `session_days` (app_config)
from when it was issued, and ends earlier when it is revoked. Neither deletes
the row.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from starlette.responses import Response

from api import db
from api.config import legacy_get_config
from api.problem import refuse

COOKIE = "jt_session"

# 32 bytes is 256 bits of entropy, beyond any guessing rate.
_TOKEN_BYTES = 32


@dataclass(frozen=True)
class Issued:
    token: str
    expires_at: datetime.datetime


@dataclass(frozen=True)
class SessionUser:
    session_id: int
    user_id: int
    sub: str
    email: str
    name: str
    groups: list[str]
    expires_at: datetime.datetime


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def lifetime() -> datetime.timedelta:
    return datetime.timedelta(days=int(legacy_get_config("session_days")))


def issue(user_id: int, *, user_agent: str | None, address: str | None) -> Issued:
    """A new session for this person. The caller sets the cookie."""
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    # An account being deleted signs in nowhere (api.accounts.deletion).
    row = db.query_one(
        "INSERT INTO user_sessions (user_id, token_hash, expires_at, user_agent, address) "
        "SELECT id, %s, now() + %s, %s, %s FROM users WHERE id = %s AND deleting_at IS NULL "
        "RETURNING expires_at",
        (_hash(token), lifetime(), user_agent, address, user_id),
    )
    if row is None:
        raise refuse(403, "ACCOUNT_DELETED", "this account has been deleted")
    return Issued(token=token, expires_at=row["expires_at"])


def resolve(token: str) -> SessionUser | None:
    """The person a live session belongs to, marking both as seen, or None
    for a token that names no live session."""
    if not token:
        return None
    row = db.query_one(
        """
        WITH s AS (
            UPDATE user_sessions SET last_used_at = now()
            WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > now()
            RETURNING id, user_id, expires_at
        )
        UPDATE users u SET last_seen_at = now() FROM s
        WHERE u.id = s.user_id AND u.deleting_at IS NULL
        RETURNING s.id AS session_id, s.expires_at, u.id, u.sub, u.email, u.name, u.groups
        """,
        (_hash(token),),
    )
    if row is None:
        return None
    return SessionUser(
        session_id=row["session_id"],
        user_id=row["id"],
        sub=row["sub"],
        email=row["email"] or "",
        name=row["name"] or "",
        groups=row["groups"] or [],
        expires_at=row["expires_at"],
    )


def revoke(token: str) -> None:
    db.execute(
        "UPDATE user_sessions SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL",
        (_hash(token),),
    )


def revoke_others(user_id: int, *, keep_session_id: int | None) -> None:
    """End every live session of this person but `keep_session_id`, as a
    password change or reset does."""
    db.execute(
        "UPDATE user_sessions SET revoked_at = now() "
        "WHERE user_id = %s AND revoked_at IS NULL AND id IS DISTINCT FROM %s",
        (user_id, keep_session_id),
    )


def set_cookie(response: Response, issued: Issued) -> None:
    """HttpOnly so no script reads it, Secure so it never crosses plain HTTP
    (browsers allow it on http://localhost), SameSite=Lax so another site's
    page cannot send it on a write, and host-only for the instance's host."""
    response.set_cookie(
        COOKIE,
        issued.token,
        expires=issued.expires_at.astimezone(datetime.UTC),
        path="/",
        httponly=True,
        secure=True,
        samesite="lax",
    )


def clear_cookie(response: Response) -> None:
    """The attributes match the ones the cookie is set with (HttpOnly,
    Secure, SameSite=Lax, host-only, path /), so the browser replaces it."""
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=True, samesite="lax")


def csrf_token(token: str) -> str:
    """The token a cookie-authenticated write sends in `X-CSRF-Token` when its
    Origin is not the instance's. Derived from the session token, which only
    the cookie holds, so a page on another site cannot compute it, and it ends
    with the session."""
    return hmac.new(token.encode("utf-8"), b"csrf", hashlib.sha256).hexdigest()


def csrf_matches(token: str, presented: str) -> bool:
    return bool(presented) and hmac.compare_digest(
        csrf_token(token).encode("utf-8"), presented.encode("utf-8")
    )
