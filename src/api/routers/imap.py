"""Connect, check, inspect and disconnect a mailbox read over IMAP.

A person gives a host, a port, a TLS mode, a username and an app password.
`/test` checks them and lists the folders without storing anything; the
connect route checks them the same way and stores them, so a mailbox that
cannot be read is refused at the form rather than found later by a sync.
Each failure has its own code, so the form can say which field to fix:
400 IMAP_HOST_REFUSED, IMAP_AUTH_FAILED or IMAP_FOLDER_MISSING, and 502
IMAP_UNREACHABLE or IMAP_TLS_UNAVAILABLE.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, SecretStr, StringConstraints

from api.auth import require_user
from api.identity import AuthedUser
from api.mail import imap, imap_accounts
from api.models import Ok
from api.problem import PROVIDER_REFUSALS, refuse
from api.queue import enqueue
from api.task_priority import Priority

router = APIRouter(prefix="/user/imap")

ImapState = Literal[
    "not_connected",
    "auth_failed",
    "unreachable",
    "folder_failed",
    "resyncing",
    "backfilling",
    "pending",
    "ok",
]
FolderState = Literal["folder_failed", "resyncing", "backfilling", "pending", "ok"]


# A folder name as LIST spells it: modified UTF-7 (RFC 3501 5.1.3), so
# printable ASCII. Anything else, CR and LF above all, could end the command
# it is sent in and start another.
FolderName = Annotated[str, StringConstraints(min_length=1, max_length=1000, pattern=r"^[ -~]+$")]


class ImapCredentials(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    # Implicit TLS (usually port 993) or STARTTLS (usually 143). There is no
    # plaintext mode: the password is never sent before TLS is up.
    security: Literal["tls", "starttls"]
    username: str = Field(min_length=1, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)
    # As LIST names them. Omitted: INBOX, and All Mail where the server has
    # one (`api.mail.imap.default_folders`).
    folders: list[FolderName] | None = Field(default=None, min_length=1, max_length=50)

    def server(self) -> imap.Server:
        return imap.Server(host=self.host.strip().lower(), port=self.port, security=self.security)


class ImapFolder(BaseModel):
    name: str
    attributes: list[str]


class ImapProbe(BaseModel):
    """Every folder the server lists, and the ones read when none are
    chosen."""

    folders: list[ImapFolder]
    default_folders: list[str]


class ImapFolderStatus(BaseModel):
    name: str
    state: FolderState
    error: str | None
    uidvalidity_changed_at: datetime.datetime | None
    sweep_completed_at: datetime.datetime | None


class ImapStatus(BaseModel):
    """The mailbox as the settings page renders it. `state` is the one
    thing to tell the person; `error` is the server's own words for a
    failure state."""

    connected: bool
    state: ImapState
    host: str | None
    port: int | None
    security: Literal["tls", "starttls"] | None
    username: str | None
    connected_at: datetime.datetime | None
    synced_at: datetime.datetime | None
    error: str | None
    folders: list[ImapFolderStatus]


def _probe(body: ImapCredentials, *, store_for: int | None) -> imap_accounts.Probe:
    password = body.password.get_secret_value()
    try:
        if store_for is None:
            return imap_accounts.probe(body.server(), body.username, password, body.folders)
        return imap_accounts.connect(
            store_for, body.server(), body.username, password, body.folders
        )
    except imap.HostRefused as exc:
        raise refuse(400, "IMAP_HOST_REFUSED", str(exc)) from exc
    except imap.AuthFailed as exc:
        raise refuse(400, "IMAP_AUTH_FAILED", f"the server refused the login: {exc}") from exc
    except imap.FolderMissing as exc:
        raise refuse(400, "IMAP_FOLDER_MISSING", str(exc)) from exc
    except imap.TlsUnavailable as exc:
        raise refuse(502, "IMAP_TLS_UNAVAILABLE", str(exc)) from exc
    except imap.Unreachable as exc:
        raise refuse(502, "IMAP_UNREACHABLE", f"could not reach the server: {exc}") from exc


def _probe_response(probe: imap_accounts.Probe) -> ImapProbe:
    return ImapProbe(
        folders=[ImapFolder(name=f.name, attributes=list(f.attributes)) for f in probe.folders],
        default_folders=probe.default_folders,
    )


@router.get("/status")
def imap_status(user: AuthedUser = Depends(require_user)) -> ImapStatus:
    return ImapStatus(**imap_accounts.status(user.id))


@router.post("/test", responses=PROVIDER_REFUSALS)
def test_imap(body: ImapCredentials, user: AuthedUser = Depends(require_user)) -> ImapProbe:
    """Log in and list the folders, storing nothing."""
    return _probe_response(_probe(body, store_for=None))


@router.post("", responses=PROVIDER_REFUSALS)
def connect_imap(body: ImapCredentials, user: AuthedUser = Depends(require_user)) -> ImapStatus:
    """Check and store the mailbox, replacing any earlier one, and start its
    first sync rather than leave it for the next hourly cycle."""
    _probe(body, store_for=user.id)
    status = imap_accounts.status(user.id)
    enqueue(
        "sync_imap",
        {"user_id": user.id},
        dedupe_key=f"imap-connect:{user.id}:{status['connected_at'].isoformat()}",
        priority=Priority.INTERACTIVE,
    )
    return ImapStatus(**status)


@router.delete("")
def disconnect_imap(user: AuthedUser = Depends(require_user)) -> Ok:
    # False is a real answer: there was no mailbox to forget.
    return Ok(ok=imap_accounts.disconnect(user.id))
