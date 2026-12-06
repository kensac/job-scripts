"""Live pushes to open pages.

A task's state goes to the admin feed and to its person's feed, and a board
row change to its person's feed, so an open page moves without a reload.

Each push is a Postgres notification on CHANNEL, sent on the caller's own
connection: a worker on any host publishes through the database it already
shares with the API, and a push made inside a transaction is delivered when
it commits and never when it rolls back. `api.live_events` listens in every
API process and serves the feeds at /v1/events and /v1/admin/events.

A notification names a kind and ids, never a row. NOTIFY refuses a payload of
NOTIFY_LIMIT bytes or more, and a board row's status is free text of any
length, so the listener reads the row's current state itself when it serves
the event.

A failed push never fails the caller's own work: a page that misses one
still shows the truth on its next read, and the feeds tell a page when it
may have missed one. Inside a transaction a failed statement has already
aborted the caller's work, so there it raises rather than hide that.

Also published to Centrifugo when CENTRIFUGO_API_URL and CENTRIFUGO_API_KEY
are set, because a frontend outside this repository may still subscribe there.
That path is deprecated in favour of the feeds above: remove `_publish`, the
two variables and every Centrifugo branch here once no deployed frontend
subscribes to Centrifugo.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import requests

from api import db
from core.pool import in_transaction

logger = logging.getLogger(__name__)

CHANNEL = "jobtracker_events"

# PostgreSQL's NOTIFY rejects a payload that is not shorter than 8000 bytes
# (the default build; docs, "NOTIFY").
NOTIFY_LIMIT = 8000

# The board fields a board event reports, in the order the events name them.
BOARD_FIELDS = ("status", "date_applied", "hidden")

CENTRIFUGO_API_URL = os.environ.get("CENTRIFUGO_API_URL", "").rstrip("/")
CENTRIFUGO_API_KEY = os.environ.get("CENTRIFUGO_API_KEY", "")

TASKS_CHANNEL = "jobtracker:tasks"

# The columns a task event is built from (task_event), read once by the
# publisher when it also posts to Centrifugo and by the listener otherwise.
# Payload fields are read one by one: the payload itself can be large.
TASK_EVENT_COLUMNS = """
    id, kind, status, attempts, progress, error,
    payload->'source' AS source, payload->'user_id' AS user_id,
    payload->'job_id' AS job_id, payload->'filter_id' AS filter_id,
    created_at, started_at, finished_at
"""


def task_event(row: dict[str, Any]) -> dict[str, Any]:
    """The event for one task row read with TASK_EVENT_COLUMNS."""
    return {
        "type": "task",
        "task": {
            "id": row["id"],
            "kind": row["kind"],
            "status": row["status"],
            "attempts": row["attempts"],
            "progress": row["progress"],
            "error": row["error"],
            "source": row["source"],
            "user_id": row["user_id"],
            # The subject the task is about, so a view can match "a task
            # about MY job finished" from the event alone. Matching by a
            # task id the page remembered from its own POST fails the moment
            # the page is reloaded or the task was started from another tab:
            # the application panel did that and sat on a finished draft.
            "job_id": row["job_id"],
            "filter_id": row["filter_id"],
            "created_at": str(row["created_at"]),
            "started_at": str(row["started_at"]) if row["started_at"] else None,
            "finished_at": str(row["finished_at"]) if row["finished_at"] else None,
        },
    }


def board_row_event(job_id: int, row: dict[str, Any]) -> dict[str, Any]:
    """One board row as it now stands: the status, date and hidden flag."""
    return {
        "type": "board_row",
        "job_id": job_id,
        "status": row.get("status"),
        "date_applied": str(row["date_applied"]) if row.get("date_applied") else None,
        "hidden": bool(row.get("hidden", False)),
    }


def board_rows_event(job_ids: list[int], values: dict[str, Any]) -> dict[str, Any]:
    """Many rows changed the same way. A null field means the write did not
    carry it, unlike board_row, where a null status is the value itself."""
    return {
        "type": "board_rows",
        "job_ids": job_ids,
        "status": values.get("status"),
        "date_applied": str(values["date_applied"]) if values.get("date_applied") else None,
        "hidden": values.get("hidden"),
    }


def _encode(notification: dict[str, Any]) -> str:
    # ASCII, so the length in characters is the length in bytes NOTIFY counts.
    return json.dumps(notification, separators=(",", ":"), ensure_ascii=True)


def _failed() -> None:
    """A notify that failed on its own statement is logged and dropped. One
    that failed inside the caller's transaction has aborted it, so it is
    raised: swallowed, the caller's commit would silently roll back."""
    if in_transaction():
        raise
    logger.exception("live event notify failed")


def _notify(payloads: list[str]) -> None:
    """Send notifications in one statement, on the open transaction when
    there is one, so they are delivered at its commit."""
    try:
        db.execute(
            "SELECT pg_notify(%s, p) FROM unnest(%s::text[]) WITH ORDINALITY AS n(p, i) ORDER BY i",
            (CHANNEL, payloads),
        )
    except Exception:
        _failed()


def _publish(channel: str, data: dict[str, Any]) -> None:
    """Fire-and-forget Centrifugo publish; the app must never depend on it."""
    if not CENTRIFUGO_API_URL or not CENTRIFUGO_API_KEY:
        return
    try:
        requests.post(
            f"{CENTRIFUGO_API_URL}/publish",
            json={"channel": channel, "data": data},
            headers={"X-API-Key": CENTRIFUGO_API_KEY},
            timeout=2,
        )
    except Exception:
        logger.debug("centrifugo publish failed", exc_info=True)


def publish_task(task_id: int) -> None:
    """Push a task's current state to the admin feed and, when the task
    belongs to a user, to that user's feed. One statement either way: the
    notification is sent by the same read that builds the Centrifugo event."""
    centrifugo = bool(CENTRIFUGO_API_URL and CENTRIFUGO_API_KEY)
    columns = TASK_EVENT_COLUMNS if centrifugo else "id"
    try:
        row = db.query_one(
            f"""
            SELECT {columns},
                   pg_notify(%(channel)s, json_build_object(
                       'kind', 'task', 'id', id, 'user_id', payload->'user_id')::text)
            FROM tasks WHERE id = %(id)s
            """,
            {"channel": CHANNEL, "id": task_id},
        )
    except Exception:
        _failed()
        return
    if not row or not centrifugo:
        return
    event = task_event(row)
    _publish(TASKS_CHANNEL, event)
    if row["user_id"] is not None:
        _publish(f"jobtracker:user.{row['user_id']}", event)


def publish_board_row(user_id: int, job_id: int, row: dict[str, Any]) -> None:
    """One board row changed for one person. Pushed to the person's feed so
    an open board moves the row at once rather than on the next reload; a
    status written from the extension at submit time is not a task, so the
    task events never carried it. `row` is the state the caller wrote, for
    Centrifugo; the feed reads the row when it serves the event."""
    _notify([_encode({"kind": "board_row", "user_id": user_id, "job_id": job_id})])
    _publish(f"jobtracker:user.{user_id}", board_row_event(job_id, row))


def publish_board_rows(user_id: int, job_ids: list[int], patch: dict[str, Any]) -> None:
    """One bulk patch changed many rows the same way: one event with the ids
    and the fields the patch carried, rather than one event per row. A
    6,000-row selection published row by row would have added seconds to a
    request built to be one round trip, and flooded the page too. The ids
    are split over as few notifications as fit under NOTIFY_LIMIT."""
    if not job_ids:
        return
    fields = [f for f in BOARD_FIELDS if patch.get(f) is not None]
    _notify(_board_rows_notifications(user_id, job_ids, fields))
    _publish(f"jobtracker:user.{user_id}", board_rows_event(job_ids, patch))


def _board_rows_notifications(user_id: int, job_ids: list[int], fields: list[str]) -> list[str]:
    head = {"kind": "board_rows", "user_id": user_id, "fields": fields}
    # The encoding with no ids, plus one comma and the digits per id.
    empty = len(_encode({**head, "job_ids": []}))
    out: list[str] = []
    chunk: list[int] = []
    size = empty
    for job_id in job_ids:
        grows = len(str(job_id)) + (1 if chunk else 0)
        if chunk and size + grows >= NOTIFY_LIMIT:
            out.append(_encode({**head, "job_ids": chunk}))
            chunk, size, grows = [], empty, len(str(job_id))
        chunk.append(job_id)
        size += grows
    out.append(_encode({**head, "job_ids": chunk}))
    return out


def notify_probe(token: str) -> None:
    """A notification only the listener that sent it looks for: proof that
    the listening connection hears what the publishers' database sends."""
    db.execute("SELECT pg_notify(%s, %s)", (CHANNEL, _encode({"kind": "probe", "token": token})))
