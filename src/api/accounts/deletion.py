"""Deleting an account: everything that is the person's.

A person deletes their own account (POST /v1/auth/account/delete), or an
administrator deletes someone else's (DELETE /v1/admin/users/{user_id}). Both
call `request`, one short transaction that makes the account unusable at
once: it sets `users.deleting_at`, which refuses every sign-in, session,
access token and proxied request for it; deletes their sessions, access
tokens and stored mail credentials; cancels their tasks; and queues the
`delete_account` task. A second request for the same account changes
nothing.

The worker (tasks.account_deletion) then deletes the rows in short
transactions of at most `BATCH_ROWS` rows each, so no statement holds locks
on a large share of a table, and a retry or a crash picks up where it left
off, because each batch selects only rows that still name the person. One
account measured 711,196 model calls and 70,338 mail messages on production
(2026-12-06); clearing those calls in one statement had not finished after
234 s on a production copy.

What happens to each table that names a person:

- Deleted: every table whose foreign key to users cascades, found from the
  database's own catalog so a table added later is included: their
  settings (and the provider key stored there), filters, saved views,
  sources and source groups, board rows and history, the board projections,
  applications, fills, answers and the answer bank, application reports,
  mail messages with their events and matches, sessions, access tokens,
  sign-in identities and their mailed links, source requests, reports,
  recommendations, ranking models and background entries. The Gmail grant
  and IMAP mailbox go in the request, their secrets with them.
- Deleted first, because their foreign keys do not cascade (`REMOVED_FIRST`):
  resumes, their revisions, text versions and parts, resume uploads and
  their parts, the record of postings they added by url (the posting stays
  in the catalog), the invitation they joined with, and their sign-in
  attempts, which hold their address with no foreign key.
- Kept without the person: each paid model call keeps its cost with
  `user_id` cleared (its foreign key's ON DELETE SET NULL is the safety net;
  the worker clears them in batches first), so spend already counted toward
  the week's instance cap and the spend history stays counted. A batch keeps
  its cost with `payer_id` cleared the same way. Columns recording who acted
  on shared records (`invites.created_by`, `task_model_overrides.changed_by`)
  are cleared by their ON DELETE SET NULL. `app_config_changes.actor_user_id`
  keeps the number, as that table already says.
- Moved: a managed board they sponsor goes to the administrator deleting
  them, or on a deletion of one's own to the longest-standing remaining
  administrator, so a public list keeps running and keeps a payer.
- Shared catalog data (postings, sources, boards) is not theirs and stays.

Outside the database, the objects their resume uploads stored and the Gmail
grant at Google are removed after the rows, retried until done.
`account_deletions` records each deletion by id: who asked, when the rows
were gone and when the cleanup finished. It holds nothing else of theirs.

The instance keeps one administrator: the last one cannot be deleted, by
anyone. The check holds the lock a group edit takes, so two administrators
deleting or demoting each other at once cannot both pass it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from api import admin_groups, db, queue, task_admission
from core.payloads.blob_parts import BlobPart

logger = logging.getLogger(__name__)

KIND = "delete_account"

# Rows per statement. Small enough that a statement holds its locks briefly,
# large enough that the heaviest account measured (711,196 model calls) is
# 72 statements.
BATCH_ROWS = 10_000


class NotFound(Exception):
    pass


class LastAdmin(Exception):
    """The person is the instance's only administrator."""


class NoSponsor(Exception):
    """The person sponsors a managed board and no administrator remains to
    take it over."""


@dataclass(frozen=True)
class Requested:
    deletion_id: int
    # True when the account was already being deleted: nothing changed.
    already: bool
    cancelled_tasks: int
    # Managed boards they sponsored, and the administrator who now does.
    boards_moved: int
    boards_moved_to: int | None


def _revocations(user_id: int) -> list[dict[str, str]]:
    rows = db.query(
        "SELECT provider, refresh_token_enc FROM user_oauth_tokens WHERE user_id = %s",
        (user_id,),
    )
    # A Fernet token is URL-safe base64, so it travels in jsonb as text.
    return [
        {"provider": r["provider"], "token": bytes(r["refresh_token_enc"]).decode("ascii")}
        for r in rows
    ]


def cancel_tasks(user_id: int) -> list[int]:
    """Their queued and running tasks, but not their own deletion."""
    return queue.cancel(
        task_admission.ACTIVE_STATUSES,
        user_id=user_id,
        except_kind=KIND,
        reason="account deleted",
    )


def request(user_id: int, *, actor_user_id: int) -> Requested:
    """Make the account `user_id` unusable and queue its deletion, as
    `actor_user_id` (the person, or an administrator). Raises NotFound,
    LastAdmin or NoSponsor and changes nothing."""
    # The groups themselves, not api.auth: the worker imports this module,
    # and api.auth would load fastapi into it (tests/test_lazy_imports.py).
    admin = sorted(admin_groups.ADMIN_GROUPS)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(%s)", (admin_groups.MEMBERSHIP_LOCK,))
        person = db.query_one(
            "SELECT id, groups, deleting_at FROM users WHERE id = %s FOR UPDATE", (user_id,)
        )
        if person is None:
            raise NotFound
        if person["deleting_at"] is not None:
            existing = db.query_one(
                "SELECT max(id) AS id FROM account_deletions WHERE user_id = %s", (user_id,)
            )
            return Requested(
                deletion_id=(existing or {}).get("id") or 0,
                already=True,
                cancelled_tasks=0,
                boards_moved=0,
                boards_moved_to=None,
            )
        # The acting administrator first, then the longest-standing one.
        successor = db.query_one(
            "SELECT id FROM users WHERE groups && %(admin)s AND id <> %(user_id)s "
            "AND deleting_at IS NULL ORDER BY id = %(actor)s DESC, id LIMIT 1",
            {"admin": admin, "user_id": user_id, "actor": actor_user_id},
        )
        if not admin_groups.ADMIN_GROUPS.isdisjoint(person["groups"] or ()) and successor is None:
            raise LastAdmin
        sponsored = db.query_one(
            "SELECT count(*) AS n FROM managed_boards WHERE sponsor_user_id = %s", (user_id,)
        )
        boards = int(sponsored["n"]) if sponsored else 0
        if boards and successor is None:
            raise NoSponsor
        if boards and successor is not None:
            db.execute(
                "UPDATE managed_boards SET sponsor_user_id = %s WHERE sponsor_user_id = %s",
                (successor["id"], user_id),
            )
        revocations = _revocations(user_id)
        for sql in (
            "UPDATE users SET deleting_at = now() WHERE id = %s",
            "DELETE FROM user_sessions WHERE user_id = %s",
            "DELETE FROM access_tokens WHERE user_id = %s",
            "DELETE FROM user_oauth_tokens WHERE user_id = %s",
            "DELETE FROM imap_mailboxes WHERE user_id = %s",
        ):
            db.execute(sql, (user_id,))
        cancelled = cancel_tasks(user_id)
        row = db.query_one(
            "INSERT INTO account_deletions (user_id, actor_user_id, revocations) "
            "VALUES (%s, %s, %s) RETURNING id",
            (user_id, actor_user_id, db.jsonb(revocations)),
        )
        assert row is not None
        queue.enqueue(KIND, {"user_id": user_id}, dedupe_key=f"delete-account:{user_id}")
    logger.warning(
        "account %s deletion asked for by %s: %s tasks cancelled, %s boards moved",
        user_id,
        actor_user_id,
        len(cancelled),
        boards,
    )
    return Requested(
        deletion_id=row["id"],
        already=False,
        cancelled_tasks=len(cancelled),
        boards_moved=boards,
        boards_moved_to=successor["id"] if boards and successor is not None else None,
    )


# --- The worker's half ---------------------------------------------------------

# Rows a foreign key does not take with the person, children first, by the
# table each empties and the condition that picks the person's rows out. Each
# condition takes %(user_id)s and %(addresses)s (their sign-in addresses).
_REMOVED_FIRST: tuple[tuple[str, str], ...] = (
    ("user_resumes", "user_id = %(user_id)s"),
    ("user_resume_revisions", "user_id = %(user_id)s"),
    (
        "resume_text_parts",
        "version_id IN (SELECT id FROM resume_text_versions WHERE user_id = %(user_id)s)",
    ),
    ("resume_text_versions", "user_id = %(user_id)s"),
    (
        "resume_upload_parts",
        "upload_id IN (SELECT id FROM resume_uploads WHERE user_id = %(user_id)s)",
    ),
    ("resume_uploads", "user_id = %(user_id)s"),
    ("posting_uploads", "uploaded_by = %(user_id)s"),
    ("invites", "used_by = %(user_id)s"),
    ("auth_attempts", "email = ANY(%(addresses)s)"),
)
REMOVED_FIRST = tuple(table for table, _ in _REMOVED_FIRST)

# Tables whose rows naming the person outlive them, changed rather than
# removed (module docstring).
MOVED = ("managed_boards",)


def _cascading() -> list[tuple[str, str]]:
    """Every (table, column) whose foreign key to users cascades, from the
    catalog, so a table added later is emptied in batches too."""
    rows = db.query(
        """
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass AND c.confdeltype = 'c'
          AND cardinality(c.conkey) = 1
        ORDER BY 1, 2
        """
    )
    return [(r["tbl"], r["col"]) for r in rows]


def _addresses(user_id: int) -> list[str]:
    rows = db.query(
        "SELECT lower(email) AS a FROM users WHERE id = %(u)s AND email <> '' "
        "UNION SELECT subject FROM user_identities WHERE user_id = %(u)s AND kind = 'password'",
        {"u": user_id},
    )
    return sorted(r["a"] for r in rows)


def _record_blob_keys(user_id: int) -> None:
    """Add the stored objects of their resume uploads to the deletion's
    record before the rows naming them go, so a crash after cannot lose
    them."""
    rows = db.query(
        "SELECT p.upload_id, p.part_index, p.sha256 FROM resume_upload_parts p "
        "JOIN resume_uploads u ON u.id = p.upload_id WHERE u.user_id = %s",
        (user_id,),
    )
    # The size is not part of a key.
    keys = [BlobPart(r["upload_id"], r["part_index"], r["sha256"], 1).key for r in rows]
    if keys:
        db.execute(
            "UPDATE account_deletions SET blob_keys = ARRAY("
            "SELECT DISTINCT k FROM unnest(blob_keys || %s::text[]) k ORDER BY k) "
            "WHERE user_id = %s AND rows_deleted_at IS NULL",
            (keys, user_id),
        )


def _in_batches(sql: str, params: dict, batch: int) -> int:
    """Run `sql`, which acts on at most %(batch)s rows, until it touches
    none; each run is its own transaction. Returns the rows touched."""
    total = 0
    while True:
        with db.transaction():
            n = db.execute_count(sql, {**params, "batch": batch})
        total += n
        if n == 0:
            return total


def delete_rows(user_id: int, *, batch: int | None = None) -> int:
    """Delete everything of the person's, in batches, then the person.
    Returns the rows touched. Safe to run again after any interruption."""
    # Only an account whose deletion was asked for, whatever a payload says.
    if (
        db.query_one("SELECT 1 FROM users WHERE id = %s AND deleting_at IS NOT NULL", (user_id,))
        is None
    ):
        return 0
    batch = batch or BATCH_ROWS
    _record_blob_keys(user_id)
    params = {"user_id": user_id, "addresses": _addresses(user_id)}
    touched = _in_batches(
        "UPDATE model_calls SET user_id = NULL WHERE id = ANY(ARRAY("
        "SELECT id FROM model_calls WHERE user_id = %(user_id)s ORDER BY id LIMIT %(batch)s))",
        params,
        batch,
    )
    touched += _in_batches(
        "UPDATE ai_batches SET payer_id = NULL WHERE id = ANY(ARRAY("
        "SELECT id FROM ai_batches WHERE payer = 'user' AND payer_id = %(user_id)s "
        "ORDER BY id LIMIT %(batch)s))",
        params,
        batch,
    )
    targets = list(_REMOVED_FIRST) + [(t, f'"{c}" = %(user_id)s') for t, c in _cascading()]
    for table, where in targets:
        touched += _in_batches(
            f"DELETE FROM {table} WHERE ctid = ANY(ARRAY("
            f"SELECT ctid FROM {table} WHERE {where} LIMIT %(batch)s))",
            params,
            batch,
        )
    with db.transaction():
        # Anything enqueued for them since the request.
        cancel_tasks(user_id)
        db.execute("DELETE FROM users WHERE id = %s", (user_id,))
        db.execute(
            "UPDATE account_deletions SET rows_deleted_at = now() "
            "WHERE user_id = %s AND rows_deleted_at IS NULL",
            (user_id,),
        )
    return touched
