"""Sync live Gmail and probe credentials.

`sync_gmail` needs a live credential; an archive file is imported from the
command line instead (api.mail.archive_import). `probe_credentials` has its
own schedule because revocation is discovered only when a token refresh is
attempted. A stalled sync cannot detect its own
revoked credential. A worker fleet once remained idle for 28 minutes while
health checks stayed green.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import os
from typing import Any

from api import db
from api.config_keys.mail import (
    MAIL_CLASSIFICATION_ENABLED,
    MAIL_RECENT_PAGES_PER_CYCLE,
    MAIL_RECONCILIATION_MESSAGES_PER_CYCLE,
    MAIL_RECONCILIATION_RANGES_PER_CYCLE,
    MAIL_SYNC_PER_CYCLE,
)
from api.mail import gmail
from api.mail import store as mail_store
from api.oauth import grants
from api.oauth.provider import GOOGLE
from api.queue import enqueue
from core.mail.importer.message import ImportedMessage
from tasks.runtime import set_progress

logger = logging.getLogger(__name__)

# Recent mail gets a quick overlapping search. Full reconciliation covers
# anything outside this window. Re-read messages dedupe on write.
SYNC_OVERLAP_DAYS = int(os.environ.get("JOBTRACKER_MAIL_SYNC_OVERLAP_DAYS", "2"))


def connected_user_ids() -> list[int]:
    """Users with a credential that is not known-dead.

    invalid_at IS NULL rather than a status column: "needs reconnect" is
    derived from the one fact that is recorded, not stored a second time where
    it could disagree with itself.
    """
    return [
        r["user_id"]
        for r in db.query(
            "SELECT user_id FROM user_oauth_tokens "
            "WHERE provider = %s AND invalid_at IS NULL ORDER BY user_id",
            (GOOGLE,),
        )
    ]


async def handle_probe_credentials(task_id: int, payload: dict[str, Any]) -> None:
    """Ask for a token and throw the answer away.

    A refresh is the only thing that can discover Google has revoked a grant,
    and the access token's own ~1h lifetime means this performs a real refresh
    roughly hourly and is a cached read otherwise. That is why there is no
    cadence constant here: the provider sets it.

    NeedsReconnect is allowed to propagate. The task fails, visibly, and
    api.health.detectors.detect() opens the alert. Catching it here would restore precisely
    the silence this handler exists to break.
    """
    users = connected_user_ids()
    set_progress(task_id, 0, len(users), "probing credentials")
    for i, user_id in enumerate(users, 1):
        grants.get_access_token(user_id)
        set_progress(task_id, i, len(users), "probing credentials")


async def handle_sync_gmail(task_id: int, payload: dict[str, Any]) -> None:
    """Read recent mail and continue a full-mailbox reconciliation.

    Run in a thread so blocking Gmail and database calls do not stall the
    worker's event loop.

    One mailbox's failure does not keep the mailboxes after it from syncing,
    as in `tasks.mail.imap_sync`: each is attempted, and the task then fails
    with the first failure, so a dead grant or a provider error is still
    heard of.
    """
    user_ids = [payload["user_id"]] if payload.get("user_id") else connected_user_ids()
    failure: Exception | None = None
    for user_id in user_ids:
        try:
            await asyncio.to_thread(_sync_one, task_id, user_id)
        except Exception as exc:
            logger.exception("gmail sync failed for user %s", user_id)
            failure = failure or exc
    if MAIL_CLASSIFICATION_ENABLED.read():
        enqueue("classify_mail", {}, dedupe_key=None)
    if failure is not None:
        raise failure


def _sync_one(task_id: int, user_id: int) -> None:
    stored = 0
    limit = MAIL_SYNC_PER_CYCLE.read()
    pages_left = MAIL_RECENT_PAGES_PER_CYCLE.read()
    page_token: str | None = None
    after = _since(user_id)
    while pages_left and stored < limit:
        ids, next_token = gmail.list_message_page(user_id, page_token=page_token, after=after)
        pages_left -= 1
        messages = [gmail.fetch_message(user_id, message_id) for message_id in ids]
        stored += _store_unseen(user_id, messages, limit - stored)
        set_progress(task_id, stored, limit, "gmail sync")
        if not next_token:
            break
        page_token = next_token
    set_progress(task_id, stored, limit, "gmail sync")
    logger.info(f"gmail sync: stored {stored} new message(s) for user {user_id}")
    _reconcile_one(task_id, user_id)


def _store_unseen(user_id: int, messages: list[ImportedMessage], limit: int) -> int:
    """Store new messages from one bounded provider page."""
    if not messages:
        return 0
    seen = mail_store.stored_ids(user_id, (m.provider_message_id for m in messages))
    new_messages = []
    for message in messages:
        if message.provider_message_id not in seen:
            new_messages.append(message)
            seen.add(message.provider_message_id)
    if new_messages:
        mail_store.store_messages(user_id, new_messages[:limit])
    return min(limit, len(new_messages))


def _reconcile_one(task_id: int, user_id: int) -> None:
    """Scan the mailbox in date ranges that resume without provider tokens.

    The cursor holds the ranges still to list and the ids listed but not yet
    read. Each step reads the cursor afresh and moves it with a
    compare-and-swap on both columns, so two syncs of one mailbox never
    advance it from the same state twice."""
    db.execute(
        "INSERT INTO gmail_scan_cursors (user_id) VALUES (%s) ON CONFLICT DO NOTHING",
        (user_id,),
    )
    ranges_left = MAIL_RECONCILIATION_RANGES_PER_CYCLE.read()
    messages_left = MAIL_RECONCILIATION_MESSAGES_PER_CYCLE.read()
    checked = 0
    while messages_left:
        cursor = db.query_one(
            "SELECT pending_ids, ranges FROM gmail_scan_cursors WHERE user_id = %s",
            (user_id,),
        )
        assert cursor is not None
        pending = list(cursor["pending_ids"])
        ranges = list(cursor["ranges"])
        if pending:
            read, finished = _read_pending(user_id, pending, ranges, messages_left)
            checked += read
            messages_left -= read
            if finished:
                break
            continue
        if not ranges:
            _restart_traversal(user_id)
            continue
        if not ranges_left:
            break
        ranges_left -= 1
        if _list_last_range(user_id, ranges):
            break
    set_progress(task_id, checked, checked, "gmail reconciliation")
    logger.info("gmail reconciliation: checked %s message(s) for user %s", checked, user_id)


def _read_pending(
    user_id: int, pending: list[str], ranges: list[list[int | None]], limit: int
) -> tuple[int, bool]:
    """Stores the unseen messages among the first `limit` pending ids and
    drops them from the cursor. Returns how many ids were read, and whether
    that finished the traversal."""
    batch_ids = pending[:limit]
    messages = [gmail.fetch_message(user_id, message_id) for message_id in batch_ids]
    _store_unseen(user_id, messages, len(messages))
    remaining = pending[len(batch_ids) :]
    advanced = db.execute_count(
        "UPDATE gmail_scan_cursors SET pending_ids = %s, updated_at = now() "
        "WHERE user_id = %s AND pending_ids = %s AND ranges = %s",
        (db.jsonb(remaining), user_id, db.jsonb(pending), db.jsonb(ranges)),
    )
    finished = bool(advanced and not remaining and not ranges)
    if finished:
        _finish_reconciliation(user_id)
    return len(batch_ids), finished


def _restart_traversal(user_id: int) -> None:
    """A completed traversal starts again on the next scheduled sync."""
    db.execute_count(
        "UPDATE gmail_scan_cursors SET ranges = '[[null, null]]'::jsonb, "
        "completed_at = NULL, updated_at = now() "
        "WHERE user_id = %s AND ranges = '[]'::jsonb AND pending_ids = '[]'::jsonb",
        (user_id,),
    )


def _list_last_range(user_id: int, ranges: list[list[int | None]]) -> bool:
    """Lists the last range: one that fits a page becomes pending ids, one
    that does not is split in two. Returns whether that finished the
    traversal."""
    start_epoch, end_epoch = ranges[-1]
    ids, next_token = gmail.list_message_page(
        user_id, after_epoch=start_epoch, before_epoch=end_epoch
    )
    if next_token:
        midpoint = _split_epoch(start_epoch, end_epoch)
        if midpoint is None:
            raise gmail.GmailError(
                "gmail has more than one page in a one-second range; the scan cannot safely advance"
            )
        # The last range is read first. Check the newer half first.
        replacement = [*ranges[:-1], [start_epoch, midpoint], [midpoint, end_epoch]]
        db.execute_count(
            "UPDATE gmail_scan_cursors SET ranges = %s, updated_at = now() "
            "WHERE user_id = %s AND pending_ids = '[]'::jsonb AND ranges = %s",
            (db.jsonb(replacement), user_id, db.jsonb(ranges)),
        )
        return False
    replacement = ranges[:-1]
    claimed = db.execute_count(
        "UPDATE gmail_scan_cursors SET pending_ids = %s, ranges = %s, "
        "completed_at = NULL, updated_at = now() "
        "WHERE user_id = %s AND pending_ids = '[]'::jsonb AND ranges = %s",
        (db.jsonb(ids), db.jsonb(replacement), user_id, db.jsonb(ranges)),
    )
    finished = bool(claimed and not ids and not replacement)
    if finished:
        _finish_reconciliation(user_id)
    return finished


def _split_epoch(start_epoch: int | None, end_epoch: int | None) -> int | None:
    """Split one search range at a whole-second boundary."""
    if start_epoch is None and end_epoch is None:
        return int(datetime.datetime.now(datetime.UTC).timestamp())
    if start_epoch is None:
        assert end_epoch is not None
        return end_epoch - max(1, abs(end_epoch))
    if end_epoch is None:
        return start_epoch + max(1, abs(start_epoch))
    if end_epoch - start_epoch <= 1:
        return None
    return (start_epoch + end_epoch) // 2


def _finish_reconciliation(user_id: int) -> None:
    db.execute(
        "UPDATE gmail_scan_cursors SET completed_at = now(), updated_at = now() "
        "WHERE user_id = %s AND pending_ids = '[]'::jsonb AND ranges = '[]'::jsonb",
        (user_id,),
    )


def _since(user_id: int) -> str | None:
    """Return the recent-search date; the full sweep covers earlier mail."""
    row = db.query_one(
        "SELECT MAX(sent_at) AS newest FROM email_messages WHERE user_id = %s", (user_id,)
    )
    newest = row["newest"] if row else None
    if newest is None:
        return None
    # Normalised to UTC before the date is taken. psycopg returns a timestamptz
    # in the session's time zone, which follows the host's TZ, so formatting it
    # directly would give a date that depends on which host ran the sync. The
    # window over-reads by SYNC_OVERLAP_DAYS, so any fixed zone is correct;
    # UTC is the one that needs no setting.
    newest = newest.astimezone(datetime.UTC)
    return (newest - datetime.timedelta(days=SYNC_OVERLAP_DAYS)).strftime("%Y/%m/%d")
