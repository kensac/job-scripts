"""A person's IMAP mailbox: checking it, storing it, and what it says now.

The password is encrypted under APP_ENCRYPTION_KEY as a Gmail refresh token
is (`api.crypto`). The state a person sees is derived when read from the
failures each sync records and the time of the last sync that finished, so
there is no stored status to disagree with them:

- `auth_failed`: the server refused the password. Syncs stop until the person
  connects again, since a login retried every hour is how a provider locks an
  account.
- `unreachable`: the last attempt could not reach the server or would not
  speak TLS with it, and no sync has finished since. Syncs keep trying.
- `folder_failed`: a folder could not be opened (deleted or renamed).
- `resyncing`: the server renumbered a folder (its UIDVALIDITY changed), and
  the folder is being read again from the start.
- `backfilling`: the first full read of a folder has not finished.
- `pending`: connected, and no sync has finished yet.
- `ok`.
"""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from typing import Any

from api import crypto, db
from api.mail import imap

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Probe:
    """What a connection check found: every folder the server lists, and the
    ones a sync reads when the person picks none."""

    folders: list[imap.Folder]
    default_folders: list[str]


@dataclass(frozen=True)
class Mailbox:
    """A stored mailbox, password decrypted, as a sync reads it."""

    user_id: int
    server: imap.Server
    username: str
    password: str
    folders: list[str]
    connected_at: datetime.datetime


def probe(server: imap.Server, username: str, password: str, folders: list[str] | None) -> Probe:
    """Log in, list the folders, and open each one a sync would read.

    Raises the client's typed errors, and FolderMissing for a chosen folder
    the server will not open, so a connection is never stored that the first
    sync would fail on."""
    with imap.session(server, username, password) as session:
        listed = session.folders()
        chosen = folders or imap.default_folders(listed)
        for folder in chosen:
            session.examine(folder)
    return Probe(folders=listed, default_folders=imap.default_folders(listed))


def connect(
    user_id: int,
    server: imap.Server,
    username: str,
    password: str,
    folders: list[str] | None,
) -> Probe:
    """Check the mailbox, then store it, replacing any earlier one.

    A reconnect clears recorded failures, as a Gmail reconnect heals a dead
    grant. Folder positions are kept only while they still describe the same
    mailbox: a different server or account gets new ones, and a folder no
    longer chosen loses its own."""
    checked = probe(server, username, password, folders)
    chosen = folders or checked.default_folders
    with db.pool.connection() as conn:
        previous = conn.execute(
            "SELECT host, port, username FROM imap_mailboxes WHERE user_id = %s FOR UPDATE",
            (user_id,),
        ).fetchone()
        same_mailbox = previous is not None and (
            previous["host"].lower(),
            previous["port"],
            previous["username"],
        ) == (server.host.lower(), server.port, username)
        conn.execute(
            """
            INSERT INTO imap_mailboxes
                (user_id, host, port, security, username, password_enc, folders)
            VALUES (%(user_id)s, %(host)s, %(port)s, %(security)s, %(username)s,
                    %(password)s, %(folders)s)
            ON CONFLICT (user_id) DO UPDATE SET
                host = EXCLUDED.host,
                port = EXCLUDED.port,
                security = EXCLUDED.security,
                username = EXCLUDED.username,
                password_enc = EXCLUDED.password_enc,
                folders = EXCLUDED.folders,
                connected_at = now(),
                synced_at = NULL,
                auth_failed_at = NULL,
                auth_error = NULL,
                connection_failed_at = NULL,
                connection_error = NULL,
                updated_at = now()
            """,
            {
                "user_id": user_id,
                "host": server.host,
                "port": server.port,
                "security": server.security,
                "username": username,
                "password": crypto.encrypt(password),
                "folders": chosen,
            },
        )
        if same_mailbox:
            conn.execute(
                "DELETE FROM imap_folder_cursors WHERE user_id = %s AND NOT (folder = ANY(%s))",
                (user_id, chosen),
            )
        else:
            conn.execute("DELETE FROM imap_folder_cursors WHERE user_id = %s", (user_id,))
    logger.info("connected imap mailbox for user %s", user_id)
    return checked


def disconnect(user_id: int) -> bool:
    """Delete the stored mailbox and its folder positions. The mail already
    read stays: it is the person's record, as it is after a Gmail
    disconnect."""
    row = db.query_one(
        "DELETE FROM imap_mailboxes WHERE user_id = %s RETURNING user_id", (user_id,)
    )
    return row is not None


def syncable_user_ids() -> list[int]:
    """People whose mailbox a sync should log in to: everyone connected whose
    password has not been refused."""
    return [
        r["user_id"]
        for r in db.query(
            "SELECT user_id FROM imap_mailboxes WHERE auth_failed_at IS NULL ORDER BY user_id"
        )
    ]


def load(user_id: int) -> Mailbox | None:
    row = db.query_one(
        "SELECT host, port, security, username, password_enc, folders, connected_at "
        "FROM imap_mailboxes WHERE user_id = %s AND auth_failed_at IS NULL",
        (user_id,),
    )
    if row is None:
        return None
    return Mailbox(
        user_id=user_id,
        server=imap.Server(host=row["host"], port=row["port"], security=row["security"]),
        username=row["username"],
        password=crypto.decrypt(row["password_enc"]),
        folders=list(row["folders"]),
        connected_at=row["connected_at"],
    )


# Each record_* is conditional on connected_at, the instant the stored
# credentials were written: a sync that started before a reconnect must not
# mark the new password refused or the new server unreachable.


def record_synced(mailbox: Mailbox) -> None:
    db.execute(
        "UPDATE imap_mailboxes SET synced_at = now(), updated_at = now() "
        "WHERE user_id = %s AND connected_at = %s",
        (mailbox.user_id, mailbox.connected_at),
    )


def record_auth_failure(mailbox: Mailbox, error: str) -> None:
    db.execute(
        "UPDATE imap_mailboxes SET auth_failed_at = now(), auth_error = %s, updated_at = now() "
        "WHERE user_id = %s AND connected_at = %s",
        (error, mailbox.user_id, mailbox.connected_at),
    )
    logger.warning("imap login refused for user %s; reconnect required", mailbox.user_id)


def record_connection_failure(mailbox: Mailbox, error: str) -> None:
    db.execute(
        "UPDATE imap_mailboxes SET connection_failed_at = now(), connection_error = %s, "
        "updated_at = now() WHERE user_id = %s AND connected_at = %s",
        (error, mailbox.user_id, mailbox.connected_at),
    )
    logger.warning("imap server for user %s unreachable: %s", mailbox.user_id, error)


def _later(a: datetime.datetime | None, b: datetime.datetime | None) -> bool:
    """Whether a happened, and after b if b happened at all."""
    return a is not None and (b is None or a > b)


def _folder_state(row: dict[str, Any]) -> str:
    if _later(row["failed_at"], row["opened_at"]):
        return "folder_failed"
    if row["uidvalidity"] is None:
        return "pending"
    if _later(row["uidvalidity_changed_at"], row["sweep_completed_at"]):
        return "resyncing"
    if row["sweep_completed_at"] is None:
        return "backfilling"
    return "ok"


# The order a mailbox's state is chosen in: the first that holds wins, so the
# state names what a person has to act on before what will resolve itself.
_FOLDER_PRECEDENCE = ("folder_failed", "resyncing", "backfilling", "pending")


def status(user_id: int) -> dict[str, Any]:
    """What the settings page renders. Never the password."""
    row = db.query_one(
        "SELECT host, port, security, username, folders, connected_at, synced_at, "
        "auth_failed_at, auth_error, connection_failed_at, connection_error "
        "FROM imap_mailboxes WHERE user_id = %s",
        (user_id,),
    )
    if row is None:
        return {
            "connected": False,
            "state": "not_connected",
            "host": None,
            "port": None,
            "security": None,
            "username": None,
            "connected_at": None,
            "synced_at": None,
            "error": None,
            "folders": [],
        }
    cursors = {
        r["folder"]: r
        for r in db.query(
            "SELECT folder, uidvalidity, sweep_completed_at, uidvalidity_changed_at, "
            "opened_at, failed_at, error FROM imap_folder_cursors WHERE user_id = %s",
            (user_id,),
        )
    }
    folders = []
    for name in row["folders"]:
        cursor = cursors.get(name)
        folder_state = _folder_state(cursor) if cursor else "pending"
        folders.append(
            {
                "name": name,
                "state": folder_state,
                "error": cursor["error"] if cursor and folder_state == "folder_failed" else None,
                "uidvalidity_changed_at": cursor["uidvalidity_changed_at"] if cursor else None,
                "sweep_completed_at": cursor["sweep_completed_at"] if cursor else None,
            }
        )
    error = None
    if row["auth_failed_at"] is not None:
        state, error = "auth_failed", row["auth_error"]
    elif _later(row["connection_failed_at"], row["synced_at"]):
        state, error = "unreachable", row["connection_error"]
    else:
        states = {f["state"] for f in folders}
        state = next((s for s in _FOLDER_PRECEDENCE if s in states), "ok")
    return {
        "connected": True,
        "state": state,
        "host": row["host"],
        "port": row["port"],
        "security": row["security"],
        "username": row["username"],
        "connected_at": row["connected_at"],
        "synced_at": row["synced_at"],
        "error": error,
        "folders": folders,
    }
