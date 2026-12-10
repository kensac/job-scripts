"""The ways a person signs in: list them, and remove one.

Adding a provider is a browser navigation (`/auth/oidc/{provider}/start`
with `link=true`); a password is added by signing up. A `proxy` identity
belongs to the proxy in front of the instance and is not removed here, and
the last identity that can sign a person in through /v1/auth now (a
provider still configured, a password while password sign-in is on for
them) is kept, so nobody removes their own way back in.
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db
from api.accounts import oidc
from api.auth import require_user
from api.config import legacy_get_config
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.identity import AuthedUser, is_admin
from api.models import Ok
from api.problem import refuse
from api.routers.admin.shared import count_of

router = APIRouter()


class IdentityNode(BaseModel):
    """`provider` is the configured provider's id for an `oidc` identity
    whose issuer is still configured, otherwise null."""

    id: int
    kind: str
    issuer: str
    provider: str | None
    created_at: datetime.datetime
    last_used_at: datetime.datetime | None


class Identities(BaseModel):
    """A connection (api.connections) of the caller's identities, oldest first."""

    nodes: list[IdentityNode]
    page_info: PageInfo
    total_count: int


_ORDER = Keyset(sort="id", sort_type="bigint", tie="id", tie_type="bigint", descending=False)


@router.get("/auth/identities")
def list_identities(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_user),
) -> Identities:
    query: dict = {}
    position = decode_cursor(after, query) if after else None
    params: dict = {"user_id": user.id, "limit": first + 1}
    rows = db.query(
        f"""
        SELECT id, kind, issuer, created_at, last_used_at FROM user_identities
        WHERE user_id = %(user_id)s AND {_ORDER.after(position, params)}
        ORDER BY {_ORDER.order_by()} LIMIT %(limit)s
        """,
        params,
    )
    by_issuer = {p.issuer: p.id for p in oidc.PROVIDERS.values()}
    nodes = [
        IdentityNode(**r, provider=by_issuer.get(r["issuer"]) if r["kind"] == "oidc" else None)
        for r in rows
    ]
    page, page_info = page_of(nodes, first, query, lambda n: position_of(n.id, n.id))
    total = count_of("SELECT count(*) AS c FROM user_identities WHERE user_id = %s", (user.id,))
    return Identities(nodes=page, page_info=page_info, total_count=total)


def _usable(identity: dict, user: AuthedUser) -> bool:
    """Whether this identity can sign the person in through /v1/auth now: a
    provider still configured, or a password while password sign-in is on
    for them."""
    if identity["kind"] == "oidc":
        return any(p.issuer == identity["issuer"] for p in oidc.PROVIDERS.values())
    if identity["kind"] == "password":
        return bool(legacy_get_config("password_login_enabled")) or is_admin(user.groups)
    return False


@router.delete("/auth/identities/{identity_id}")
def remove_identity(identity_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    # A device's token changes no way of signing in, as it cannot change the
    # password or link a provider (api.accounts.access_tokens).
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "remove a sign-in method from a signed-in browser")
    with db.transaction():
        rows = db.query(
            "SELECT id, kind, issuer FROM user_identities WHERE user_id = %s FOR UPDATE",
            (user.id,),
        )
        target = next((r for r in rows if r["id"] == identity_id), None)
        if target is None:
            raise refuse(404, "NOT_FOUND", "no such identity")
        if target["kind"] == "proxy":
            raise refuse(409, "PROXY_IDENTITY", "the proxy in front of this instance owns it")
        if not any(r["id"] != identity_id and _usable(r, user) for r in rows):
            raise refuse(409, "LAST_IDENTITY", "this is the only way you can sign in")
        db.execute("DELETE FROM user_identities WHERE id = %s", (identity_id,))
    return Ok()
