"""Deleting an account after its request (api.accounts.deletion).

`handle_delete_account` deletes the person's rows in batches
(`deletion.delete_rows`), then cleans up what they left outside the
database. Each `account_deletions` row lists the payload store objects the person's
resume uploads stored and the provider grants to revoke. A run removes what
it can, takes each finished item off its row, and marks the row finished
once both lists are empty. Anything that failed stays listed, and the
scheduler enqueues another run every cycle while a row is unfinished
(api.worker_lifecycle.scheduling), so a store or provider that was down is
tried again until it answers.

Deleting an object that is already gone succeeds, and a provider that
answers anything but a server error about a grant has dropped it or never
held it, so a run repeated after a crash halfway changes nothing.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from api import db
from api.accounts import deletion
from api.oauth import grants
from core.payloads.objects import PayloadStore
from tasks.runtime import set_progress

logger = logging.getLogger(__name__)


def _unfinished() -> list[dict[str, Any]]:
    return db.query(
        "SELECT id, blob_keys, revocations FROM account_deletions "
        "WHERE finished_at IS NULL AND rows_deleted_at IS NOT NULL ORDER BY id"
    )


def _remove_objects(deletion_id: int, keys: list[str]) -> int:
    """Delete each object, taking it off the row once it is gone. Returns how
    many are left."""
    objects = PayloadStore.from_env().objects
    left = 0
    for key in keys:
        try:
            objects.delete(key)
        except Exception:
            logger.exception("deleting stored object of account deletion %s", deletion_id)
            left += 1
            continue
        db.execute(
            "UPDATE account_deletions SET blob_keys = array_remove(blob_keys, %s) WHERE id = %s",
            (key, deletion_id),
        )
    return left


def _revoke_grants(deletion_id: int, revocations: list[dict[str, str]]) -> int:
    """Revoke each grant at its provider, taking it off the row once the
    provider has answered. Returns how many are left."""
    left = 0
    for grant in revocations:
        try:
            grants.revoke(grant["token"].encode("ascii"))
        except Exception:
            logger.warning(
                "revoking a %s grant of account deletion %s failed; retried next cycle",
                grant["provider"],
                deletion_id,
                exc_info=True,
            )
            left += 1
            continue
        db.execute(
            "UPDATE account_deletions SET revocations = COALESCE("
            "(SELECT jsonb_agg(v) FROM jsonb_array_elements(revocations) v WHERE v <> %s), "
            "'[]'::jsonb) WHERE id = %s",
            (db.jsonb(grant), deletion_id),
        )
    return left


def finish_deletions() -> tuple[int, int]:
    """Clean up after every unfinished deletion. Returns how many finished
    and how many are still waiting on something."""
    finished = waiting = 0
    for row in _unfinished():
        left = _remove_objects(row["id"], list(row["blob_keys"] or []))
        left += _revoke_grants(row["id"], list(row["revocations"] or []))
        if left:
            waiting += 1
            continue
        db.execute(
            "UPDATE account_deletions SET finished_at = now() "
            "WHERE id = %s AND blob_keys = '{}' AND revocations = '[]'::jsonb",
            (row["id"],),
        )
        finished += 1
    return finished, waiting


async def handle_delete_account(task_id: int, payload: dict[str, Any]) -> None:
    user_id = payload.get("user_id")
    touched = 0
    if user_id is not None:
        touched = await asyncio.to_thread(deletion.delete_rows, int(user_id))
    finished, waiting = await asyncio.to_thread(finish_deletions)
    set_progress(
        task_id,
        finished,
        finished + waiting,
        "account deletions finished",
        {"rows": touched},
    )
