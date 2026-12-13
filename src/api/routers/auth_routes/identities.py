"""The ways a person signs in: list them, and remove one
(api.accounts.identities, which keeps the proxy's and the last usable one).

Adding a provider is a browser navigation (`/auth/oidc/{provider}/start`
with `link=true`); a password is added by signing up.
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db
from api.accounts import identities, oidc
from api.auth import require_user
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.identity import AuthedUser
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


@router.delete("/auth/identities/{identity_id}")
def remove_identity(identity_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    # A device's token changes no way of signing in, as it cannot change the
    # password or link a provider (api.accounts.access_tokens).
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "remove a sign-in method from a signed-in browser")
    try:
        identities.remove(user.id, identity_id, groups=user.groups)
    except identities.UnknownIdentity:
        raise refuse(404, "NOT_FOUND", "no such identity") from None
    except identities.ProxyIdentity:
        raise refuse(409, "PROXY_IDENTITY", "the proxy in front of this instance owns it") from None
    except identities.LastIdentity:
        raise refuse(409, "LAST_IDENTITY", "this is the only way you can sign in") from None
    return Ok()
