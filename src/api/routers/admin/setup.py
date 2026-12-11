"""The setup checklist: whether this instance is ready to track jobs, item by
item, and how to finish each one.

A new instance is set up in three places: its environment (`.env`, read at
start), the admin config (app_config, changed at runtime), and the signed-in
administrator's own account (a mailbox, the extension, the sources they
follow). Each item reads the thing that decides it, the same function the
code that depends on it reads, so the list cannot say ready while that code
says otherwise. Where an item is fixed says how: `environment` items need the
file edited and the containers restarted, `admin` items change on the config
page, `account` items on the person's own pages.

Nothing here carries a secret. An item says which variables are missing by
name, never what a set one holds.
"""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, embedding_settings, fetching, instance, outbound_mail
from api.config_keys.fleet import AI_PAUSED, WEEKLY_SPEND_CAP_USD
from api.fleet import WORKER_FRESH
from api.identity import AuthedUser
from api.oauth.provider import GOOGLE
from api.routers.admin.shared import require_admin
from core import pricing, routing
from core.providers import registry

router = APIRouter()

SetupKey = Literal[
    "public_url",
    "worker",
    "model_key",
    "spend_cap",
    "sources",
    "following",
    "mail",
    "mailbox",
    "extension",
    "browser",
    "embeddings",
]

# Who changes it: the environment (edit .env and restart the containers),
# the admin config page, or the signed-in person's own pages.
Where = Literal["environment", "admin", "account"]


class SetupItem(BaseModel):
    """One thing an instance needs, or can use. `status`: `done`, `todo`
    (not set up), or `attention` (set up, and something is wrong with it).
    `required` items are what a working tracker needs; the rest add
    something. `detail` says what the instance sees now and `fix` what to do,
    null once done; `href` is the web app's page where it is done, a path
    under the app, null when it is done in the environment."""

    key: SetupKey
    status: Literal["done", "todo", "attention"]
    required: bool
    where: Where
    detail: str
    fix: str | None
    href: str | None


class InstanceSetup(BaseModel):
    """`ready`: every required item is done. Items come in the order to do
    them."""

    ready: bool
    items: list[SetupItem]


_RESTART = "then run docker compose up -d to restart the api and the worker"
_GOOGLE_ENV = ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET")


def _done(key: SetupKey, required: bool, where: Where, detail: str, href: str | None) -> SetupItem:
    return SetupItem(
        key=key, status="done", required=required, where=where, detail=detail, fix=None, href=href
    )


def _public_url() -> SetupItem:
    if instance.PUBLIC_URL is not None:
        return _done(
            "public_url",
            True,
            "environment",
            f"Links in mail and the Gmail callback use {instance.PUBLIC_URL}.",
            None,
        )
    return SetupItem(
        key="public_url",
        status="todo",
        required=True,
        where="environment",
        detail="The instance has no address: it sends no digests, Gmail cannot connect, and a "
        "signed-in write from a browser needs its CSRF token.",
        fix="Set JOBTRACKER_PUBLIC_URL in .env to the address this app is served from, such as "
        f"https://jobs.example.com, {_RESTART}.",
        href=None,
    )


def _workers() -> int:
    row = db.query_one(
        "SELECT count(*) AS n FROM worker_status WHERE last_seen > now() - %s::interval",
        (WORKER_FRESH,),
    )
    return int(row["n"]) if row else 0


def _worker(live: int) -> SetupItem:
    if live:
        return _done(
            "worker",
            True,
            "environment",
            f"{live} worker{'s' if live != 1 else ''} running.",
            "/admin/queue",
        )
    return SetupItem(
        key="worker",
        status="todo",
        required=True,
        where="environment",
        detail=f"No worker has reported in the last {WORKER_FRESH}, so nothing is pulled, "
        "checked or read.",
        fix="Start the worker with docker compose up -d worker, and read docker compose logs "
        "worker if it stops.",
        href=None,
    )


def _model_key() -> SetupItem:
    keyed = sorted(routing.keyed_providers())
    if keyed:
        return _done(
            "model_key",
            True,
            "environment",
            f"The instance holds a key for {', '.join(keyed)}.",
            "/admin/models",
        )
    names = ", ".join(p.api_key_env for p in registry.PROVIDERS.values())
    return SetupItem(
        key="model_key",
        status="todo",
        required=True,
        where="environment",
        detail="The instance holds no model provider key, so no posting is checked and no "
        "mail is read.",
        fix=f"Set at least one of {names} in .env, {_RESTART}.",
        href=None,
    )


def _spend_cap() -> SetupItem:
    href = "/admin/config?q=weekly_spend_cap_usd"
    if AI_PAUSED.read():
        return SetupItem(
            key="spend_cap",
            status="attention",
            required=True,
            where="admin",
            detail="AI work is paused: nothing new is checked or drafted on the instance's keys.",
            fix="Turn off ai_paused in the admin config when you want work to run.",
            href="/admin/config?q=ai_paused",
        )
    cap = WEEKLY_SPEND_CAP_USD.read()
    if cap > 0:
        return _done(
            "spend_cap",
            True,
            "admin",
            f"Work on the instance's keys stops at ${cap} a week.",
            href,
        )
    return SetupItem(
        key="spend_cap",
        status="attention",
        required=True,
        where="admin",
        detail="No weekly cap: spend on the instance's keys has no limit.",
        fix="Set weekly_spend_cap_usd in the admin config to the most a week may cost.",
        href=href,
    )


def _sources() -> SetupItem:
    row = db.query_one("SELECT count(*) FILTER (WHERE active) AS n FROM sources")
    active = int(row["n"]) if row else 0
    boards = db.query_one("SELECT count(*) AS n FROM managed_boards")
    managed = int(boards["n"]) if boards else 0
    if active:
        return _done(
            "sources",
            True,
            "admin",
            f"{active} source{'s' if active != 1 else ''} switched on"
            + (f", {managed} managed board{'s' if managed != 1 else ''}." if managed else "."),
            "/admin/sources",
        )
    return SetupItem(
        key="sources",
        status="todo",
        required=True,
        where="admin",
        detail="No source is switched on, so nothing is pulled.",
        fix="Add the starter catalog, a reviewed list of public employers' boards, in one "
        "step; or add sources one by one.",
        href="/admin/sources",
    )


def _following(user_id: int) -> SetupItem:
    row = db.query_one("SELECT count(*) AS n FROM user_source_set WHERE user_id = %s", (user_id,))
    followed = int(row["n"]) if row else 0
    if followed:
        return _done(
            "following",
            True,
            "account",
            f"You follow {followed} source{'s' if followed != 1 else ''}.",
            "/sources",
        )
    return SetupItem(
        key="following",
        status="todo",
        required=True,
        where="account",
        detail="You follow no source, so your board stays empty.",
        fix="Follow a bundle or single sources on your Sources page.",
        href="/sources",
    )


def _mail() -> SetupItem:
    missing = outbound_mail.missing()
    if not missing:
        return _done(
            "mail", False, "environment", f"Mail is sent from {outbound_mail.MAIL_FROM}.", None
        )
    return SetupItem(
        key="mail",
        status="todo",
        required=False,
        where="environment",
        detail="The instance sends no mail: no invites, digests or health alerts.",
        fix=f"Set {', '.join(missing)} in .env (an SMTP relay with STARTTLS and a login), "
        f"{_RESTART}.",
        href=None,
    )


def _gmail_available() -> bool:
    return all(os.environ.get(name) for name in _GOOGLE_ENV) and instance.PUBLIC_URL is not None


def _mailbox(user_id: int) -> SetupItem:
    href = "/settings"
    grant = db.query_one(
        "SELECT account_email, invalid_at FROM user_oauth_tokens "
        "WHERE user_id = %s AND provider = %s",
        (user_id, GOOGLE),
    )
    if grant is not None and grant["invalid_at"] is None:
        email = grant["account_email"]
        return _done(
            "mailbox",
            False,
            "account",
            f"Gmail is connected{f' as {email}' if email else ''}.",
            href,
        )
    box = db.query_one(
        "SELECT username, connected_at, auth_failed_at FROM imap_mailboxes WHERE user_id = %s",
        (user_id,),
    )
    if box is not None:
        if box["auth_failed_at"] is not None and box["auth_failed_at"] >= box["connected_at"]:
            return SetupItem(
                key="mailbox",
                status="attention",
                required=False,
                where="account",
                detail=f"The IMAP server refused the password for {box['username']}, so mail "
                "is not read.",
                fix="Connect the mailbox again with a new app password.",
                href=href,
            )
        return _done("mailbox", False, "account", f"IMAP is connected as {box['username']}.", href)
    if grant is not None:
        return SetupItem(
            key="mailbox",
            status="attention",
            required=False,
            where="account",
            detail="Google refused the Gmail grant, so mail is not read.",
            fix="Connect Gmail again in Settings.",
            href=href,
        )
    if _gmail_available():
        fix = "Connect Gmail, or a mailbox over IMAP with an app password, in Settings."
    else:
        callback = instance.link(instance.GMAIL_CALLBACK) or (
            "JOBTRACKER_PUBLIC_URL followed by " + instance.GMAIL_CALLBACK
        )
        fix = (
            "Connect a mailbox over IMAP with an app password in Settings. To connect Gmail "
            f"instead, set {' and '.join(_GOOGLE_ENV)} in .env from a Google OAuth client "
            f"with {callback} as its redirect URI, {_RESTART}."
        )
    return SetupItem(
        key="mailbox",
        status="todo",
        required=False,
        where="account",
        detail="No mailbox is connected, so applications are not tracked from your mail.",
        fix=fix,
        href=href,
    )


def _extension(user_id: int) -> SetupItem:
    row = db.query_one(
        "SELECT count(*) AS n, count(last_used_at) AS used FROM access_tokens "
        "WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    )
    tokens = int(row["n"]) if row else 0
    if tokens:
        return _done(
            "extension",
            False,
            "account",
            f"{tokens} device{'s' if tokens != 1 else ''} paired.",
            "/extension",
        )
    return SetupItem(
        key="extension",
        status="todo",
        required=False,
        where="account",
        detail="The browser extension is not paired, so it cannot fill application forms.",
        fix="Install the extension and pair it on the Extension page.",
        href="/extension",
    )


def _browser(live: int) -> SetupItem:
    if fetching.browser_available():
        return _done(
            "browser", False, "environment", "A worker reads pages with the browser.", None
        )
    if not live:
        detail = "No worker is running, so no page is read."
        fix = "Start the worker first."
    else:
        detail = (
            "Every worker runs without the browser, so pages that need one to render are not read."
        )
        fix = f"Remove JOBTRACKER_BROWSER_FETCH=0 from the worker's environment, {_RESTART}."
    return SetupItem(
        key="browser",
        status="todo",
        required=False,
        where="environment",
        detail=detail,
        fix=fix,
        href=None,
    )


def _embeddings() -> SetupItem:
    href = "/admin/config?q=embedding_endpoint"
    model = embedding_settings.endpoint().model
    if not model:
        return SetupItem(
            key="embeddings",
            status="todo",
            required=False,
            where="admin",
            detail="No embedding model is set, so For you and the tech scope are off.",
            fix="Set embedding_endpoint in the admin config to an OpenAI-compatible embeddings "
            "endpoint and model.",
            href=href,
        )
    if pricing.rates_for(model) is None:
        return SetupItem(
            key="embeddings",
            status="attention",
            required=False,
            where="admin",
            detail=f"{model} has no price, so no posting is embedded with it.",
            fix="Price the model under model prices; a local model can be priced at zero.",
            href="/admin/model-prices",
        )
    reason = embedding_settings.unavailable()
    if reason is not None:
        return SetupItem(
            key="embeddings",
            status="attention",
            required=False,
            where="admin",
            detail=f"Embedding with {model}, and no posting has a vector yet.",
            fix=reason,
            href=href,
        )
    return _done("embeddings", False, "admin", f"Postings are embedded with {model}.", href)


@router.get("/setup")
def instance_setup(user: AuthedUser = Depends(require_admin)) -> InstanceSetup:
    """What this instance has set up and what it lacks, for its
    administrator. The account items are the signed-in administrator's own."""
    live = _workers()
    items = [
        _public_url(),
        _worker(live),
        _model_key(),
        _spend_cap(),
        _sources(),
        _following(user.id),
        _mail(),
        _mailbox(user.id),
        _extension(user.id),
        _browser(live),
        _embeddings(),
    ]
    ready = all(item.status == "done" for item in items if item.required)
    return InstanceSetup(ready=ready, items=items)
