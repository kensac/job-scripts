"""A person's applicant accounts on hiring sites (api.apply.accounts).

Every row is the caller's own: each statement is scoped by `user_id`, and an
id that is not the caller's is a 404, never another person's account. The
password leaves only in the extension's fill read (`POST` and `credentials`)
and the owner's reveal; the list never carries it, and no event or log does.
"""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import apply, db
from api.apply import accounts
from api.auth import AuthedUser, require_user
from api.connections import MAX_FIRST, PageInfo, cursor_for, decode_cursor
from api.models import Ok
from api.problem import refuse
from api.routers.apply_routes.events import record_apply_event

router = APIRouter()

_COLUMNS = "id, host, ats, company, email, created_at, signed_up_at, signed_in_at"

# A site's clock and the browser's are not the server's. A verification read
# looks this far before the moment the extension names, so a message sent in
# the second the button was pressed is not missed.
_CLOCK_MARGIN = datetime.timedelta(minutes=2)


class ApplyAccount(BaseModel):
    """One account, without its password. `signed_up_at` null means the
    credentials were made but the site has not accepted a sign-up with them."""

    id: int
    host: str
    ats: str
    company: str | None
    email: str
    created_at: datetime.datetime
    signed_up_at: datetime.datetime | None
    signed_in_at: datetime.datetime | None


class AccountCredentials(BaseModel):
    """What the extension fills: the account and its password. `created` is
    true when this call made the credentials."""

    account: ApplyAccount
    password: str
    created: bool


class AccountPassword(BaseModel):
    password: str


class AccountList(BaseModel):
    nodes: list[ApplyAccount]
    page_info: PageInfo
    total_count: int


class AccountVerification(BaseModel):
    """`found` carries a code, a link on the account's own site, or both;
    `waiting` means nothing has arrived yet; `unavailable` names why the
    mailbox could not be read (MAILBOX_NOT_CONFIGURED, MAILBOX_LOGIN_FAILED,
    MAILBOX_UNREACHABLE)."""

    status: str
    code: str | None
    link: str | None
    reason: str | None


class AccountPut(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    # The extension's reader for the site ("workday", "icims", "oraclecloud").
    ats: str = Field(pattern=r"^[a-z0-9]{1,40}$")
    company: str | None = Field(default=None, max_length=200)


def _host(url: str) -> str:
    host = accounts.site_host(url)
    if not host:
        raise refuse(422, "INVALID_URL", "an account belongs to an https site")
    return host


def _owned(account_id: int, user_id: int) -> ApplyAccount:
    row = db.query_one_as(
        ApplyAccount,
        f"SELECT {_COLUMNS} FROM apply_accounts WHERE id = %s AND user_id = %s",
        (account_id, user_id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown account")
    return row


def _credentials(user_id: int, host: str) -> tuple[ApplyAccount, bytes] | None:
    row = db.query_one(
        f"SELECT {_COLUMNS}, password_enc FROM apply_accounts WHERE user_id = %s AND host = %s",
        (user_id, host),
    )
    if not row:
        return None
    sealed = bytes(row.pop("password_enc"))
    return ApplyAccount(**row), sealed


@router.post("/user/apply/accounts")
def make_account(body: AccountPut, user: AuthedUser = Depends(require_user)) -> AccountCredentials:
    """The site's account, made the first time: an address from the profile
    and a fresh password. A site that already has one gets it back unchanged,
    so a second press never replaces credentials the site has accepted."""
    host = _host(body.url)
    existing = _credentials(user.id, host)
    if existing:
        account, sealed = existing
        return AccountCredentials(account=account, password=accounts.unseal(sealed), created=False)
    email = accounts.address_for(apply.load_profile(user.id), host)
    if not email:
        raise refuse(
            422,
            "NO_ACCOUNT_EMAIL",
            "set an email or an account email domain on your profile first",
        )
    password = accounts.generate_password()
    inserted = db.query_one_as(
        ApplyAccount,
        "INSERT INTO apply_accounts (user_id, host, ats, company, email, password_enc) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (user_id, host) DO NOTHING "
        f"RETURNING {_COLUMNS}",
        (user.id, host, body.ats, body.company, email, accounts.seal(password)),
    )
    if inserted is None:
        # Another request for the same site won the insert; its credentials stand.
        raced = _credentials(user.id, host)
        assert raced
        return AccountCredentials(
            account=raced[0], password=accounts.unseal(raced[1]), created=False
        )
    record_apply_event("apply_account_made", user, host=host, ats=body.ats)
    return AccountCredentials(account=inserted, password=password, created=True)


@router.get("/user/apply/accounts/credentials")
def account_credentials(
    url: str = Query(max_length=2000), user: AuthedUser = Depends(require_user)
) -> AccountCredentials:
    """The site's account for a sign-in; 404 NO_ACCOUNT when there is none."""
    found = _credentials(user.id, _host(url))
    if not found:
        raise refuse(404, "NO_ACCOUNT", "no account for this site")
    account, sealed = found
    return AccountCredentials(account=account, password=accounts.unseal(sealed), created=False)


def _stamp(account_id: int, user_id: int, column: str) -> ApplyAccount:
    row = db.query_one_as(
        ApplyAccount,
        f"UPDATE apply_accounts SET {column} = now() WHERE id = %s AND user_id = %s "
        f"RETURNING {_COLUMNS}",
        (account_id, user_id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown account")
    return row


@router.post("/user/apply/accounts/{account_id}/signed-up")
def account_signed_up(account_id: int, user: AuthedUser = Depends(require_user)) -> ApplyAccount:
    """The site accepted the sign-up the extension filled."""
    return _stamp(account_id, user.id, "signed_up_at")


@router.post("/user/apply/accounts/{account_id}/signed-in")
def account_signed_in(account_id: int, user: AuthedUser = Depends(require_user)) -> ApplyAccount:
    """The site accepted a sign-in the extension filled. A site that took a
    sign-in has the account, so an unstamped sign-up is stamped too."""
    _stamp(account_id, user.id, "signed_in_at")
    return db.query_one_as(
        ApplyAccount,
        "UPDATE apply_accounts SET signed_up_at = COALESCE(signed_up_at, now()) "
        f"WHERE id = %s AND user_id = %s RETURNING {_COLUMNS}",
        (account_id, user.id),
    ) or _owned(account_id, user.id)


@router.get("/user/apply/accounts/{account_id}/verification")
def account_verification(
    account_id: int,
    since: datetime.datetime,
    user: AuthedUser = Depends(require_user),
) -> AccountVerification:
    """The code or link in the newest email to the account's address since
    `since` (when the extension pressed the site's button), read from the
    mailbox the account addresses are delivered to (api.apply.code_mail)."""
    account = _owned(account_id, user.id)
    if since.tzinfo is None:
        since = since.replace(tzinfo=datetime.UTC)
    found = accounts.verification(
        email=account.email, host=account.host, since=since - _CLOCK_MARGIN
    )
    return AccountVerification(
        status=found.status, code=found.code, link=found.link, reason=found.reason
    )


@router.get("/user/apply/accounts")
def list_accounts(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    user: AuthedUser = Depends(require_user),
) -> AccountList:
    """The person's accounts, newest first, without passwords."""
    query: dict = {}
    params: dict = {"uid": user.id, "limit": first + 1}
    keyset = ""
    if after:
        position = decode_cursor(after, query)
        if not (
            isinstance(position, list)
            and len(position) == 2
            and isinstance(position[0], str)
            and isinstance(position[1], int)
        ):
            raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
        params["at"], params["id"] = datetime.datetime.fromisoformat(position[0]), position[1]
        keyset = "AND (created_at, id) < (%(at)s, %(id)s)"
    rows = db.query_as(
        ApplyAccount,
        f"SELECT {_COLUMNS} FROM apply_accounts WHERE user_id = %(uid)s {keyset} "
        "ORDER BY created_at DESC, id DESC LIMIT %(limit)s",
        params,
    )
    total = db.query_one("SELECT count(*) AS n FROM apply_accounts WHERE user_id = %s", (user.id,))
    more = len(rows) > first
    rows = rows[:first]
    end = rows[-1] if rows else None
    return AccountList(
        nodes=rows,
        page_info=PageInfo(
            end_cursor=cursor_for(query, [end.created_at.isoformat(), end.id]) if end else None,
            has_next_page=more,
        ),
        total_count=total["n"] if total else 0,
    )


@router.get("/user/apply/accounts/{account_id}/password")
def reveal_password(account_id: int, user: AuthedUser = Depends(require_user)) -> AccountPassword:
    """The owner's reveal, for the account page on the site."""
    row = db.query_one(
        "SELECT password_enc FROM apply_accounts WHERE id = %s AND user_id = %s",
        (account_id, user.id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown account")
    return AccountPassword(password=accounts.unseal(bytes(row["password_enc"])))


@router.delete("/user/apply/accounts/{account_id}")
def delete_account(account_id: int, user: AuthedUser = Depends(require_user)) -> Ok:
    """Forgets the credentials here. The account on the hiring site stays;
    closing it is the site's own setting."""
    if not db.query_one(
        "DELETE FROM apply_accounts WHERE id = %s AND user_id = %s RETURNING id",
        (account_id, user.id),
    ):
        raise refuse(404, "NOT_FOUND", "unknown account")
    return Ok()
