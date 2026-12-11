"""Import a mail archive (a Google Takeout mbox or an Outlook .olm) into a
person's mailbox, and the command that starts it.

The archive is read where it sits, in the process that was handed its path:

    docker compose cp mail.mbox worker:/data/mail.mbox
    docker compose exec worker python -m api.mail.archive_import <email> /data/mail.mbox

Run in the process rather than queued, because a queued task runs on
whichever worker claims it, and that worker need not see the file: a fleet
host, or any host once payloads live in a bucket. The process holds the file,
so the process reads it. An interrupted run is simply run again: messages
dedupe on write (api.mail.store), so a re-run replays the archive without
doubling it.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

from api import db
from api.config_keys.mail import MAIL_CLASSIFICATION_ENABLED
from api.mail import store as mail_store
from api.queue import enqueue
from core.mail.importer.archive import read_archive
from core.mail.importer.message import ImportedMessage

logger = logging.getLogger(__name__)

# Rows read from an archive before flushing. The archive readers stream, so
# this bounds memory rather than the file: 38,685 messages at ~6KB of retained
# body is well over 200MB if accumulated, and these hosts already have
# "cannot allocate memory" as a named transient failure.
IMPORT_FLUSH = int(os.environ.get("JOBTRACKER_MAIL_IMPORT_FLUSH", "500"))

# Called with the messages written so far and whether the archive is done.
Progress = Callable[[int, bool], None]


def import_archive(user_id: int, path: Path, progress: Progress) -> int:
    """Store every message in the archive at `path` for this person,
    returning how many rows were written. Refuses a missing file rather
    than importing nothing and reporting success: a silent no-op looks
    identical to an empty archive."""
    if not path.is_file():
        raise FileNotFoundError(f"archive not found: {path}")
    # Raises on an unsupported extension before anything is read.
    messages = read_archive(path)
    stored = 0
    pending: list[ImportedMessage] = []
    for message in messages:
        pending.append(message)
        if len(pending) >= IMPORT_FLUSH:
            stored += mail_store.store_messages(user_id, pending)
            pending = []
            progress(stored, False)
    if pending:
        stored += mail_store.store_messages(user_id, pending)
    progress(stored, True)
    logger.info(f"archive import: {stored} message(s) from {path.name} for user {user_id}")
    return stored


def queue_backfill_classification() -> None:
    """Backfill classification is a different model and a different cost
    profile from the ongoing trickle, so it is flagged rather than inferred."""
    if MAIL_CLASSIFICATION_ENABLED.read():
        enqueue("classify_mail", {"backfill": True}, dedupe_key=None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m api.mail.archive_import",
        description="Import a Google Takeout mbox or an Outlook .olm into a person's mail.",
    )
    parser.add_argument("email", help="the email of the account the mail belongs to")
    parser.add_argument("path", type=Path, help="the archive, as this container sees it")
    args = parser.parse_args(argv)
    email = args.email.strip().lower()
    rows = db.query("SELECT id FROM users WHERE lower(email) = %s ORDER BY id", (email,))
    if len(rows) != 1:
        found = "No account has" if not rows else f"{len(rows)} accounts have"
        print(f"{found} the email {email}.", file=sys.stderr)
        return 1
    user_id = rows[0]["id"]

    def report(stored: int, done: bool) -> None:
        print(f"{'imported' if done else 'importing'}: {stored:,} message(s)", flush=True)

    try:
        stored = import_archive(user_id, args.path, report)
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    queue_backfill_classification()
    print(f"Imported {stored:,} message(s) from {args.path.name} into {email}'s mail.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from core.pool import pool

    try:
        raise SystemExit(main())
    finally:
        pool.close()
