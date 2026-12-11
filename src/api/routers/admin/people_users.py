"""Administrative user ledger and per-person detail."""

from __future__ import annotations

import datetime
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from api import db, identity, model_calls, scoping, sorting, user_settings
from api.accounts import deletion, oidc, reset_password, sessions
from api.board import populations
from api.budget import entitlements
from api.config_keys.access import GROUPS_FOLLOW_IDENTITY_PROVIDER
from api.connections import MAX_FIRST, PageInfo, SortKey, SortStack, decode_cursor, page_of
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import require_admin

router = APIRouter()
logger = logging.getLogger(__name__)


# Whitelisted sort keys for the users ledger: key -> (expression over the
# columns of the query below, its type for the cursor, whether it can be
# NULL). A key cannot reach anything the row does not already show. Email and
# name are the only nullable columns; the counts are counts.
_USERS_SORTABLE = {
    "last_seen_at": ("last_seen_at", "timestamptz", False),
    "created_at": ("created_at", "timestamptz", False),
    "email": ("lower(email)", "text", True),
    "name": ("lower(name)", "text", True),
    "acted_on": ("acted_on", "bigint", False),
    "working_set": ("working_set", "bigint", False),
    "visible": ("visible", "bigint", False),
    "enabled_filters": ("enabled_filters", "bigint", False),
    "sources": ("sources", "bigint", False),
    "owner_tokens_week": ("owner_tokens_week", "numeric", False),
}


class UserLedgerRow(BaseModel):
    """One person, with the counts the ledger sorts on. Each is a
    correlated count rather than a join, so a person with no board rows and no
    filters still appears with zeros.

    `acted_on`, `working_set` and `visible` are the three labelled
    populations (phase 2b): postings the person acted on, postings their
    filters picked, postings they can see.

    `has_byo_key` says whether they hold their own provider key, which is what
    decides whose budget their runs come out of. The key itself never leaves
    the database.
    """

    id: int
    sub: str
    email: str | None
    name: str | None
    groups: list[str]
    created_at: datetime.datetime
    last_seen_at: datetime.datetime
    # Set while the account is being deleted (api.accounts.deletion).
    deleting_at: datetime.datetime | None
    has_byo_key: bool
    ai_provider: str | None
    ai_model: str | None
    bypass_sponsorship_filter: bool | None
    acted_on: int
    working_set: int
    visible: int
    enabled_filters: int
    sources: int
    owner_tokens_week: int


class UserLedger(BaseModel):
    """A connection (api.connections), in the order of the sort stack and
    then id. `sort`, `dir` and `sorts` echo the sort that was applied and
    `sortable` enumerates the keys, so the page renders the active sort
    without duplicating the default and never has to guess what it may ask
    for."""

    nodes: list[UserLedgerRow]
    page_info: PageInfo
    total_count: int
    sort: str
    dir: str
    sorts: list[dict[str, str]]
    sortable: list[str]


@router.get("/users")
def list_users(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    sort: str = "last_seen_at",
    dir: str = "desc",
    ids: str | None = None,
    user: AuthedUser = Depends(require_admin),
) -> UserLedger:
    """The `first` people after the cursor `after`."""
    sorts = sorting.parse(sort, dir, _USERS_SORTABLE, "last_seen_at")
    # ids= is a bulk lookup, so a page naming many people (the queue names
    # each task's user) reads them in one request. Ids that are not integers
    # are ignored rather than refused, so a malformed selection returns what
    # it can.
    wanted = scoping.user_ids(ids)
    scope = "WHERE u.id = ANY(%(ids)s)" if ids is not None else ""
    query = {"ids": wanted if ids is not None else None, "sorts": sorts}
    position = decode_cursor(after, query) if after else None
    keys = [
        SortKey(
            _USERS_SORTABLE[s["key"]][0],
            _USERS_SORTABLE[s["key"]][1],
            s["dir"] == "desc",
            _USERS_SORTABLE[s["key"]][2],
        )
        for s in sorts
    ]
    # The id is unique, so it ends every order.
    order = SortStack((*keys, SortKey("id", "bigint", descending=False, nullable=False)))
    params = {"limit": first + 1, "ids": wanted}
    after_clause = order.after(position, params)
    # Each row's position is read as the order computes it, so a cursor
    # cannot disagree with the database's lower().
    sort_columns = ", ".join(f"{k.expression} AS sort_{i}" for i, k in enumerate(order.keys))
    rows = db.query(
        f"""
        SELECT ledger.*, {sort_columns} FROM (
        SELECT u.id, u.sub, u.email, u.name, u.groups, u.created_at, u.last_seen_at,
               u.deleting_at,
               s.api_key_enc IS NOT NULL AS has_byo_key,
               s.ai_provider, s.ai_model, s.bypass_sponsorship_filter,
               {populations.per_user_counts("u.id")},
               (SELECT COUNT(*) FROM user_filters uf
                WHERE uf.user_id = u.id AND uf.enabled) AS enabled_filters,
               (SELECT COUNT(*) FROM user_source_set us WHERE us.user_id = u.id) AS sources,
               COALESCE((SELECT SUM(a.total_tokens) FROM model_calls a
                         WHERE a.user_id = u.id AND a.key_source = 'owner'
                           AND a.created_at > now() - interval '7 days'), 0) AS owner_tokens_week
        FROM users u {user_settings.join("s", "u.id")}
        {scope}
        ) ledger
        WHERE {after_clause}
        ORDER BY {order.order_by()} LIMIT %(limit)s
        """,
        params,
    )
    positions = {
        r["id"]: order.position([r.pop(f"sort_{i}") for i in range(len(order.keys))]) for r in rows
    }
    nodes, page_info = page_of(rows, first, query, lambda r: positions[r["id"]])
    total = db.query_one(f"SELECT count(*) AS n FROM users u {scope}", {"ids": wanted})
    people = [UserLedgerRow(**r) for r in nodes]
    return UserLedger(
        nodes=people,
        page_info=page_info,
        total_count=total["n"] if total else 0,
        sort=sorts[0]["key"],
        dir=sorts[0]["dir"],
        sorts=sorts,
        sortable=sorted(_USERS_SORTABLE),
    )


class UserProfile(BaseModel):
    """A person and their settings, minus anything secret. `criteria` and
    `ai_params` are shaped by what the person saved, so neither is declared
    further."""

    id: int
    sub: str
    email: str | None
    name: str | None
    groups: list[str]
    created_at: datetime.datetime
    last_seen_at: datetime.datetime
    # Set while the account is being deleted (api.accounts.deletion).
    deleting_at: datetime.datetime | None
    ai_provider: str | None
    ai_model: str | None
    ai_params: dict[str, Any] | None
    bypass_sponsorship_filter: bool | None
    criteria: dict[str, Any] | None
    has_byo_key: bool


class GroupGrant(BaseModel):
    """A group this person is in that carries a budget. A null budget is
    uncapped, which is a real answer and not a missing one."""

    group_name: str
    weekly_token_budget: int | None


class UserBudget(BaseModel):
    """Which cap applies to this person, resolved here rather than left to the
    page. The Users page showed a weekly total one click from a page showing a
    5,000,000 budget with nothing saying which cap applied to whom, which
    invited the reading that an uncapped owner was over budget.

    `owner_key` is whether they spend on the shared key at all; somebody on
    their own key has no cap to be under. `by_default` says the cap is the
    instance's `default_weekly_token_budget`, since no group of theirs has a
    budget; `granted_by` is then empty.
    """

    owner_key: bool
    weekly_token_budget: int | None
    spent_this_week: int
    granted_by: list[GroupGrant]
    by_default: bool


class SpendDay(BaseModel):
    day: datetime.date
    # Null: the call's record did not say whose key.
    key_source: str | None
    tokens: int
    calls: int


class SpendPurpose(BaseModel):
    purpose: str
    model: str | None
    tokens: int
    calls: int


class BoardStatusCount(BaseModel):
    """`status` is 'not_applied' where the row has none, so every board row is
    counted under some heading."""

    status: str
    count: int
    hidden: int


class UserFilterRow(BaseModel):
    """A person's filters, without their prompts: this page is about who they
    are, and the prompt is theirs to read on their own screen."""

    id: int
    name: str
    enabled: bool
    on_ambiguous: str
    fail_closed: bool
    updated_at: datetime.datetime


class UploadCounts(BaseModel):
    total: int
    failed: int


class ReportCounts(BaseModel):
    open: int
    total: int


class RecentTask(BaseModel):
    id: int
    kind: str
    status: str
    worker: str | None
    created_at: datetime.datetime
    finished_at: datetime.datetime | None


class UserDetail(BaseModel):
    """Everything one person's page shows: who they are, what they may spend
    and what they have spent, what their board and filters look like, and the
    last ten things the fleet did for them."""

    user: UserProfile
    budget: UserBudget
    spend_by_day: list[SpendDay]
    spend_by_purpose: list[SpendPurpose]
    board: list[BoardStatusCount]
    filters: list[UserFilterRow]
    sources: list[str]
    uploads: UploadCounts
    reports: ReportCounts
    recent_tasks: list[RecentTask]


@router.get("/users/{user_id}")
def user_detail(user_id: int, user: AuthedUser = Depends(require_admin)) -> UserDetail:
    profile = db.query_one_as(
        UserProfile,
        f"""
        SELECT u.id, u.sub, u.email, u.name, u.groups, u.created_at, u.last_seen_at,
               u.deleting_at,
               s.ai_provider, s.ai_model, s.ai_params, s.bypass_sponsorship_filter,
               s.criteria, s.api_key_enc IS NOT NULL AS has_byo_key
        FROM users u {user_settings.join("s", "u.id")}
        WHERE u.id = %s
        """,
        (user_id,),
    )
    if not profile:
        raise refuse(404, "NOT_FOUND", "unknown user")
    member_groups = profile.groups
    owner_key, weekly_cap = entitlements.owner_budget(member_groups)
    uploads = db.query_one_as(
        UploadCounts,
        "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE status = 'failed') AS failed "
        "FROM posting_uploads WHERE uploaded_by = %s",
        (user_id,),
    )
    reports = db.query_one_as(
        ReportCounts,
        "SELECT COUNT(*) FILTER (WHERE status = 'open') AS open, COUNT(*) AS total "
        "FROM reports WHERE user_id = %s",
        (user_id,),
    )
    # Aggregates with no GROUP BY, so each is exactly one row.
    assert uploads is not None and reports is not None
    return UserDetail(
        user=profile,
        budget=UserBudget(
            owner_key=owner_key,
            # None means uncapped, which is a real answer and not a missing one.
            weekly_token_budget=weekly_cap,
            spent_this_week=entitlements.spent_this_week(user_id) if owner_key else 0,
            granted_by=db.query_as(
                GroupGrant,
                "SELECT group_name, weekly_token_budget FROM group_budgets "
                "WHERE group_name = ANY(%s) ORDER BY group_name",
                (member_groups,),
            ),
            by_default=entitlements.by_default(member_groups),
        ),
        spend_by_day=[SpendDay(**r) for r in model_calls.user_spend_by_day(user_id)],
        spend_by_purpose=[SpendPurpose(**r) for r in model_calls.user_spend_by_purpose(user_id)],
        board=db.query_as(
            BoardStatusCount,
            """
            SELECT COALESCE(NULLIF(status, ''), 'not_applied') AS status,
                   COUNT(*) AS count, COUNT(*) FILTER (WHERE hidden) AS hidden
            FROM user_jobs WHERE user_id = %s GROUP BY 1 ORDER BY 2 DESC
            """,
            (user_id,),
        ),
        filters=db.query_as(
            UserFilterRow,
            "SELECT id, name, enabled, on_ambiguous, fail_closed, updated_at "
            "FROM user_filters WHERE user_id = %s ORDER BY id",
            (user_id,),
        ),
        sources=[
            r["source"]
            for r in db.query(
                "SELECT source FROM user_source_set WHERE user_id = %s ORDER BY source",
                (user_id,),
            )
        ],
        uploads=uploads,
        reports=reports,
        recent_tasks=db.query_as(
            RecentTask,
            """
            SELECT id, kind, status, worker, created_at, finished_at
            FROM tasks WHERE payload->>'user_id' = %s ORDER BY id DESC LIMIT 10
            """,
            (str(user_id),),
        ),
    )


class GroupsBody(BaseModel):
    groups: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    ] = Field(max_length=100)


class StoredGroups(BaseModel):
    """`overwritten_by` names what will replace this edit, when anything
    will, which is only while `groups_follow_identity_provider` is on:
    `proxy`, the trusted proxy's `X-User-Groups` at the person's next proxied
    request; or a provider id, whose groups claim replaces them at the next
    sign-in through it (admin groups only when that provider maps an
    `ADMIN_GROUP`). Empty: the edit stands."""

    groups: list[str]
    overwritten_by: list[str]


def _overwritten_by(user_id: int) -> list[str]:
    if not GROUPS_FOLLOW_IDENTITY_PROVIDER.read():
        return []
    rows = db.query(
        "SELECT kind, issuer FROM user_identities WHERE user_id = %s AND kind IN ('proxy', 'oidc')",
        (user_id,),
    )
    found: list[str] = []
    # Every account the proxy has seen holds a proxy identity, and the proxy
    # may forward that person again.
    if any(r["kind"] == "proxy" for r in rows):
        found.append("proxy")
    issuers = {r["issuer"] for r in rows if r["kind"] == "oidc"}
    found += sorted(p.id for p in oidc.PROVIDERS.values() if p.groups_claim and p.issuer in issuers)
    return found


@router.put("/users/{user_id}/groups")
def put_user_groups(
    user_id: int, body: GroupsBody, user: AuthedUser = Depends(require_admin)
) -> StoredGroups:
    """Set the groups stored for a person, which decide administration,
    budgets and board access for their sessions and access tokens. The edit
    stands unless `groups_follow_identity_provider` is on, when an identity
    provider that sends groups replaces it at its next word; the answer's
    `overwritten_by` says whether one will. This edit cannot demote
    the last person stored as an administrator; a proxy or provider removing
    admin groups at sign-in is the identity provider's decision and is not
    checked here."""
    groups = sorted(set(body.groups))
    admin = sorted(identity.ADMIN_GROUPS)
    with db.transaction():
        # Serialise these edits so two administrators demoting each other at
        # once cannot both pass the check below.
        db.execute("SELECT pg_advisory_xact_lock(%s)", (identity.MEMBERSHIP_LOCK,))
        before = db.query_one("SELECT groups FROM users WHERE id = %s FOR UPDATE", (user_id,))
        if before is None:
            raise refuse(404, "NOT_FOUND", "unknown user")
        db.execute("UPDATE users SET groups = %s WHERE id = %s", (groups, user_id))
        remaining = db.query_one(
            "SELECT EXISTS (SELECT 1 FROM users WHERE groups && %s AND deleting_at IS NULL) AS any",
            (admin,),
        )
        if identity.is_admin(before["groups"] or []) and not (remaining and remaining["any"]):
            raise refuse(409, "LAST_ADMIN", "the instance must keep an administrator")
    return StoredGroups(groups=groups, overwritten_by=_overwritten_by(user_id))


class GeneratedPassword(BaseModel):
    """A generated password, shown this once and stored only as its hash.
    Hand it to the person; they sign in with it and set their own."""

    password: str


@router.post("/users/{user_id}/password")
def reset_user_password(
    user_id: int,
    request: Request,
    response: Response,
    user: AuthedUser = Depends(require_admin),
) -> GeneratedPassword:
    """Give a person's password account a new generated password, with no
    mail needed, and end every session and access token of theirs (the
    caller's own session stays when the person is the caller). The same as
    `python -m api.accounts.reset_password` (api.accounts.reset_password)."""
    current: sessions.SessionUser | None = getattr(request.state, "session", None)
    keep = current.session_id if current and current.user_id == user_id else None
    password = reset_password.reset(user_id, keep_session_id=keep)
    if password is None:
        if db.query_one("SELECT 1 FROM users WHERE id = %s", (user_id,)) is None:
            raise refuse(404, "NOT_FOUND", "unknown user")
        raise refuse(409, "NO_PASSWORD", "this account signs in without a password")
    # A secret: no cache along the way keeps it.
    response.headers["Cache-Control"] = "no-store"
    logger.info("administrator %s reset the password of user %s", user.id, user_id)
    return GeneratedPassword(password=password)


class DeletedUser(BaseModel):
    """What asking for a person's deletion touched. They are unusable from
    now on and a worker deletes their rows; these are the things that
    outlive them. `already` is true when an earlier request had asked."""

    user_id: int
    already: bool
    # The managed boards they sponsored, now sponsored by `boards_moved_to`.
    boards_moved: int
    boards_moved_to: int | None
    # Their queued and running tasks, stopped.
    cancelled_tasks: int


@router.delete("/users/{user_id}", status_code=202)
def delete_user(user_id: int, user: AuthedUser = Depends(require_admin)) -> DeletedUser:
    """Delete a person and everything that is theirs (api.accounts.deletion).
    Their sessions and access tokens stop working at once, and a worker
    deletes their rows. Recorded in `account_deletions` as deleted by the
    caller, by id alone. The caller's
    own account is deleted from their account page, which asks them to
    confirm it, and the last administrator cannot be deleted."""
    if user_id == user.id:
        raise refuse(
            409, "DELETE_OWN_ACCOUNT", "delete your own account from your account settings"
        )
    try:
        deleted = deletion.request(user_id, actor_user_id=user.id)
    except deletion.NotFound:
        raise refuse(404, "NOT_FOUND", "unknown user") from None
    except deletion.LastAdmin:
        raise refuse(409, "LAST_ADMIN", "the instance must keep an administrator") from None
    except deletion.NoSponsor:
        raise refuse(
            409, "BOARDS_NEED_SPONSOR", "no administrator remains to take over their boards"
        ) from None
    logger.info("administrator %s deleted user %s", user.id, user_id)
    return DeletedUser(
        user_id=user_id,
        already=deleted.already,
        boards_moved=deleted.boards_moved,
        boards_moved_to=deleted.boards_moved_to,
        cancelled_tasks=deleted.cancelled_tasks,
    )
