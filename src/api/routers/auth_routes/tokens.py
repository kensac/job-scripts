"""A person's personal access tokens: mint one for a device, list them, and
revoke one (api.accounts.access_tokens)."""

from __future__ import annotations

import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, StringConstraints

from api import db
from api.accounts import access_tokens
from api.auth import require_user
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.identity import AuthedUser
from api.models import Ok
from api.problem import refuse
from api.routers.admin.shared import count_of

router = APIRouter()


class TokenBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class MintedToken(BaseModel):
    """`token` is shown this once and never again; the device keeps it."""

    id: int
    name: str
    token: str
    created_at: datetime.datetime


class AccessTokenNode(BaseModel):
    id: int
    name: str
    created_at: datetime.datetime
    last_used_at: datetime.datetime | None


class AccessTokens(BaseModel):
    """A connection (api.connections) of the person's live tokens, newest first."""

    nodes: list[AccessTokenNode]
    page_info: PageInfo
    total_count: int


# Newest first by id, its own tie-break; idx_access_tokens_user serves it.
_ORDER = Keyset(sort="id", sort_type="bigint", tie="id", tie_type="bigint", descending=True)


@router.post("/auth/tokens", status_code=201)
def mint_token(body: TokenBody, user: AuthedUser = Depends(require_user)) -> MintedToken:
    """Mint a token for a device. Only a signed-in browser (or the proxy) may:
    a token cannot mint another."""
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "mint a token from a signed-in browser")
    token_id, token = access_tokens.mint(user.id, body.name)
    row = db.query_one("SELECT created_at FROM access_tokens WHERE id = %s", (token_id,))
    assert row is not None
    return MintedToken(id=token_id, name=body.name, token=token, created_at=row["created_at"])


@router.get("/auth/tokens")
def list_tokens(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_user),
) -> AccessTokens:
    query: dict = {}
    position = decode_cursor(after, query) if after else None
    params: dict = {"user_id": user.id, "limit": first + 1}
    rows = db.query_as(
        AccessTokenNode,
        f"""
        SELECT id, name, created_at, last_used_at FROM access_tokens
        WHERE user_id = %(user_id)s AND revoked_at IS NULL AND {_ORDER.after(position, params)}
        ORDER BY {_ORDER.order_by()} LIMIT %(limit)s
        """,
        params,
    )
    nodes, page_info = page_of(rows, first, query, lambda r: position_of(r.id, r.id))
    total = count_of(
        "SELECT count(*) AS c FROM access_tokens WHERE user_id = %s AND revoked_at IS NULL",
        (user.id,),
    )
    return AccessTokens(nodes=nodes, page_info=page_info, total_count=total)


@router.delete("/auth/tokens/{token_id}")
def revoke_token(token_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    """Revoke one of the caller's tokens. A token may revoke itself, which is
    how a device signs out."""
    # A token may end only itself: one lifted from a device must not sign the
    # person out of their other devices.
    if user.via == "token" and token_id != user.token_id:
        raise refuse(403, "TOKEN_NOT_ALLOWED", "revoke another token from a signed-in browser")
    if not access_tokens.revoke(user.id, token_id):
        raise refuse(404, "NOT_FOUND", "no such token")
    return Ok()
