"""Sync mailboxes connected over IMAP.

Each chosen folder is read two ways, as a Gmail mailbox is
(`tasks.mail.sync`): new mail, and a full sweep that revisits the whole
folder and starts again once it has, so a message the new-mail read could not
see is still found. Within one UIDVALIDITY a server gives every message that
arrives a UID higher than any before it (RFC 3501 2.3.1.1), so new mail is
exactly the UIDs above the highest one read and needs no overlap window:
Gmail's date search needs one only because a date is not an order. Both
reads ask for Message-IDs first and fetch the body only of a message the
person does not already have from any source, Gmail and archives included.

When the server changes a folder's UIDVALIDITY its UIDs mean nothing any
more, so both positions restart from the top. Every message is read again
and deduplicates on write; the folder shows as resyncing until that sweep
completes.

The per-cycle budgets are Gmail's (`mail_sync_per_cycle`,
`mail_reconciliation_messages_per_cycle`), per mailbox, shared evenly between
its folders so a large INBOX cannot keep All Mail from ever being swept. They
never discard mail: what a cycle does not reach, the next one does.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
from typing import Any

from api import db
from api.config_keys.mail import (
    MAIL_CLASSIFICATION_ENABLED,
    MAIL_RECONCILIATION_MESSAGES_PER_CYCLE,
    MAIL_SYNC_PER_CYCLE,
)
from api.mail import imap, imap_accounts
from api.mail import store as mail_store
from api.queue import enqueue
from core.mail.importer.message import ImportedMessage
from core.mail.importer.rfc822 import read_rfc822
from tasks.runtime import set_progress

logger = logging.getLogger(__name__)

SOURCE = "imap"

# Every cursor write holds only while the mailbox is still the one the sync
# loaded: a sync that started before a reconnect must not write the old
# server's positions over the new mailbox's.
_SAME_MAILBOX = (
    "EXISTS (SELECT 1 FROM imap_mailboxes "
    "WHERE user_id = %(user_id)s AND connected_at = %(connected_at)s)"
)


async def handle_sync_imap(task_id: int, payload: dict[str, Any]) -> None:
    """Sync one person's mailbox, or everyone's. In a thread, because the
    IMAP client and the database calls block.

    A mailbox that fails in a way nobody anticipated does not keep the
    mailboxes after it from syncing: each is attempted, and the task fails
    afterwards with the first such failure, so the operator still hears of
    it."""
    user_ids = (
        [int(payload["user_id"])] if payload.get("user_id") else imap_accounts.syncable_user_ids()
    )
    stored = 0
    failure: Exception | None = None
    for user_id in user_ids:
        try:
            stored += await asyncio.to_thread(sync_mailbox, task_id, user_id)
        except Exception as exc:
            logger.exception("imap sync failed for user %s", user_id)
            failure = failure or exc
    if stored and MAIL_CLASSIFICATION_ENABLED.read():
        enqueue("classify_mail", {}, dedupe_key=None)
    if failure is not None:
        raise failure


def sync_mailbox(task_id: int, user_id: int) -> int:
    """Read one mailbox and record how it went. Returns the messages stored.

    A refused login, an unreachable server and a folder that will not open
    are recorded where the person sees them and do not fail the task: they
    are about one person's mailbox, and a failed task alerts the operator."""
    mailbox = imap_accounts.load(user_id)
    if mailbox is None:
        return 0
    recent = MAIL_SYNC_PER_CYCLE.read()
    sweep = MAIL_RECONCILIATION_MESSAGES_PER_CYCLE.read()
    shares = max(1, len(mailbox.folders))
    stored = 0
    try:
        with imap.session(mailbox.server, mailbox.username, mailbox.password) as session:
            for folder in mailbox.folders:
                try:
                    stored += _sync_folder(
                        session,
                        mailbox,
                        folder,
                        recent=math.ceil(recent / shares),
                        sweep=math.ceil(sweep / shares),
                    )
                except imap.FolderMissing as exc:
                    _record_folder_failure(mailbox, folder, str(exc))
                set_progress(task_id, stored, 0, "imap sync")
    except imap.AuthFailed as exc:
        imap_accounts.record_auth_failure(mailbox, str(exc))
        return stored
    except (imap.Unreachable, imap.HostRefused) as exc:
        imap_accounts.record_connection_failure(mailbox, str(exc))
        return stored
    imap_accounts.record_synced(mailbox)
    logger.info("imap sync: stored %s new message(s) for user %s", stored, user_id)
    return stored


def _sync_folder(
    session: imap.Session, mailbox: imap_accounts.Mailbox, folder: str, *, recent: int, sweep: int
) -> int:
    uidvalidity = session.examine(folder)
    cursor = _opened(session, mailbox, folder, uidvalidity, recent)
    if cursor is None:
        return 0
    stored = _read_new(session, mailbox, folder, cursor, recent)
    cursor = _cursor(mailbox.user_id, folder)
    if cursor is None or cursor["uidvalidity"] != uidvalidity:
        return stored
    return stored + _sweep(session, mailbox, folder, cursor, sweep)


def _cursor(user_id: int, folder: str) -> dict[str, Any] | None:
    return db.query_one(
        "SELECT uidvalidity, high_uid, sweep_below FROM imap_folder_cursors "
        "WHERE user_id = %s AND folder = %s",
        (user_id, folder),
    )


def _params(mailbox: imap_accounts.Mailbox, folder: str, **values: Any) -> dict[str, Any]:
    return {
        "user_id": mailbox.user_id,
        "connected_at": mailbox.connected_at,
        "folder": folder,
        **values,
    }


def _opened(
    session: imap.Session,
    mailbox: imap_accounts.Mailbox,
    folder: str,
    uidvalidity: int,
    recent: int,
) -> dict[str, Any] | None:
    """The folder's cursor under this UIDVALIDITY, started afresh when the
    folder is new or the server renumbered it.

    A fresh start reads the newest `recent` messages as new mail and sweeps
    everything below them, so the newest mail arrives in the first cycle
    and the rest follows. Every write is conditional on the state it was
    decided from, so two syncs of one mailbox cannot both move a cursor from
    the same place. Returns None when the mailbox was replaced or
    disconnected meanwhile.
    """
    row = _cursor(mailbox.user_id, folder)
    if row is not None and row["uidvalidity"] == uidvalidity:
        db.execute(
            "UPDATE imap_folder_cursors SET opened_at = now(), updated_at = now() "
            f"WHERE user_id = %(user_id)s AND folder = %(folder)s AND {_SAME_MAILBOX}",
            _params(mailbox, folder),
        )
        return row
    previous = row["uidvalidity"] if row is not None else None
    newest = session.uids(limit=recent, newest=True)
    first = newest[0] if newest else 1
    db.execute(
        f"""
        INSERT INTO imap_folder_cursors
            (user_id, folder, uidvalidity, high_uid, sweep_below, opened_at)
        SELECT %(user_id)s, %(folder)s, %(uidvalidity)s, %(high)s, %(below)s, now()
        WHERE {_SAME_MAILBOX}
        ON CONFLICT (user_id, folder) DO UPDATE SET
            uidvalidity = EXCLUDED.uidvalidity,
            high_uid = EXCLUDED.high_uid,
            sweep_below = EXCLUDED.sweep_below,
            uidvalidity_changed_at = CASE
                WHEN imap_folder_cursors.uidvalidity IS NULL
                THEN imap_folder_cursors.uidvalidity_changed_at
                ELSE now() END,
            opened_at = now(),
            updated_at = now()
        WHERE imap_folder_cursors.uidvalidity IS NOT DISTINCT FROM %(previous)s
        """,
        _params(
            mailbox,
            folder,
            uidvalidity=uidvalidity,
            high=first - 1,
            below=first,
            previous=previous,
        ),
    )
    if previous is not None:
        logger.warning(
            "imap folder %r for user %s changed UIDVALIDITY %s -> %s; reading it again",
            folder,
            mailbox.user_id,
            previous,
            uidvalidity,
        )
    fresh = _cursor(mailbox.user_id, folder)
    return fresh if fresh is not None and fresh["uidvalidity"] == uidvalidity else None


def _read_new(
    session: imap.Session,
    mailbox: imap_accounts.Mailbox,
    folder: str,
    cursor: dict[str, Any],
    budget: int,
) -> int:
    """New mail, oldest first, so the position only ever moves past mail
    that is stored."""
    uids = session.uids(above=cursor["high_uid"], limit=budget)
    if not uids:
        return 0
    stored = _read(session, mailbox.user_id, uids)
    db.execute(
        "UPDATE imap_folder_cursors SET high_uid = %(high)s, updated_at = now() "
        "WHERE user_id = %(user_id)s AND folder = %(folder)s "
        f"AND uidvalidity = %(uidvalidity)s AND high_uid = %(old)s AND {_SAME_MAILBOX}",
        _params(
            mailbox,
            folder,
            high=uids[-1],
            uidvalidity=cursor["uidvalidity"],
            old=cursor["high_uid"],
        ),
    )
    return stored


def _sweep(
    session: imap.Session,
    mailbox: imap_accounts.Mailbox,
    folder: str,
    cursor: dict[str, Any],
    budget: int,
) -> int:
    """The next stretch of the full sweep, newest first. A completed sweep
    starts again from the top on the next cycle."""
    where = (
        "WHERE user_id = %(user_id)s AND folder = %(folder)s "
        f"AND uidvalidity = %(uidvalidity)s AND {_SAME_MAILBOX}"
    )
    below = cursor["sweep_below"]
    if below is None:
        below = cursor["high_uid"] + 1
        db.execute(
            "UPDATE imap_folder_cursors SET sweep_below = %(below)s, updated_at = now() "
            f"{where} AND sweep_below IS NULL",
            _params(mailbox, folder, below=below, uidvalidity=cursor["uidvalidity"]),
        )
    # One more than the budget, to learn whether the sweep goes on below it.
    uids = session.uids(below=below, limit=budget + 1, newest=True)
    batch = uids[-budget:]
    stored = _read(session, mailbox.user_id, batch) if batch else 0
    if len(batch) < len(uids):
        db.execute(
            "UPDATE imap_folder_cursors SET sweep_below = %(next)s, updated_at = now() "
            f"{where} AND sweep_below = %(below)s",
            _params(mailbox, folder, next=batch[0], below=below, uidvalidity=cursor["uidvalidity"]),
        )
    else:
        db.execute(
            "UPDATE imap_folder_cursors SET sweep_below = NULL, sweep_completed_at = now(), "
            f"updated_at = now() {where} AND sweep_below = %(below)s",
            _params(mailbox, folder, below=below, uidvalidity=cursor["uidvalidity"]),
        )
    return stored


def _read(session: imap.Session, user_id: int, uids: list[int]) -> int:
    """Store the messages among these UIDs the person does not have yet.

    A message with no Message-ID cannot be recognised before its body is
    read, so its body is always fetched, and it is keyed by a hash of its
    bytes: the same message in INBOX and All Mail, or read again after a
    renumbering, is then still one row, and one already stored is not
    written or counted again."""
    headers = session.headers(uids)
    seen = mail_store.stored_ids(user_id, (h.message_id for h in headers if h.message_id))
    wanted = [h for h in headers if h.message_id is None or h.message_id not in seen]
    stored = 0
    pending: list[ImportedMessage] = []
    pending_bytes = 0
    for uid, raw in session.bodies(wanted):
        message = read_rfc822(
            raw, source=SOURCE, fallback_id=f"imap-sha256-{hashlib.sha256(raw).hexdigest()}"
        )
        if message is None:
            logger.warning("imap: unparsable message uid %s for user %s", uid, user_id)
            continue
        pending.append(message)
        pending_bytes += len(raw)
        if pending_bytes >= imap.FETCH_BYTES or len(pending) >= mail_store.INSERT_CHUNK:
            stored += _store_new(user_id, pending)
            pending, pending_bytes = [], 0
    if pending:
        stored += _store_new(user_id, pending)
    return stored


def _store_new(user_id: int, messages: list[ImportedMessage]) -> int:
    seen = mail_store.stored_ids(user_id, (m.provider_message_id for m in messages))
    new = {m.provider_message_id: m for m in messages if m.provider_message_id not in seen}
    return mail_store.store_messages(user_id, new.values()) if new else 0


def _record_folder_failure(mailbox: imap_accounts.Mailbox, folder: str, error: str) -> None:
    db.execute(
        f"""
        INSERT INTO imap_folder_cursors (user_id, folder, failed_at, error)
        SELECT %(user_id)s, %(folder)s, now(), %(error)s
        WHERE {_SAME_MAILBOX}
        ON CONFLICT (user_id, folder) DO UPDATE SET
            failed_at = now(), error = EXCLUDED.error, updated_at = now()
        """,
        _params(mailbox, folder, error=error),
    )
    logger.warning(
        "imap folder %r for user %s could not be opened: %s", folder, mailbox.user_id, error
    )
