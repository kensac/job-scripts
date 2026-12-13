"""A resume PDF arriving in verified parts, and what becomes of it.

An upload is `receiving` while the client sends parts, `processing` once
every byte is in and the worker has been asked to read it, then `ready`
(saved as the resume `completed_resume_id`) or `failed` (with `error`, and
may be completed again). Every change to `resume_uploads` and
`resume_upload_parts` is made here; the bytes themselves live in the object
store (core.payloads.blob_parts).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from api import db, queue
from api.problem import refuse
from api.resumes.revisions import lock_owner, save_resume
from api.task_priority import Priority
from core.payloads.blob_parts import BlobPartStore

# An upload as the client sees it.
UPLOAD_COLUMNS = "id, status, size, received_size, next_part, completed_resume_id, error"


def _select(upload_id: uuid.UUID, user_id: int, *, lock: bool = False) -> dict | None:
    return db.query_one(
        f"SELECT {UPLOAD_COLUMNS} FROM resume_uploads WHERE id = %s AND user_id = %s"
        + (" FOR UPDATE" if lock else ""),
        (upload_id, user_id),
    )


def find(upload_id: uuid.UUID, user_id: int) -> dict | None:
    """The person's upload as UPLOAD_COLUMNS, or None when it is not theirs."""
    return _select(upload_id, user_id)


def start(user_id: int, name: str, filename: str, size: int) -> dict:
    """A new upload of `size` bytes, to be saved as the resume `name`;
    returns it as UPLOAD_COLUMNS."""
    row = db.query_one(
        f"INSERT INTO resume_uploads (id, user_id, name, filename, size) "
        f"VALUES (%s, %s, %s, %s, %s) RETURNING {UPLOAD_COLUMNS}",
        (uuid.uuid4(), user_id, name, filename, size),
    )
    assert row is not None
    return row


def store_part(upload_id: uuid.UUID, user_id: int, index: int, data: bytes) -> dict:
    """Receive one part in three steps, so a retry of the same bytes is safe
    at any point; returns the upload as UPLOAD_COLUMNS.

    1. Under the upload's row lock, check the part is the next one (or an
       exact replay of an earlier one) and record an unverified receipt.
    2. Outside any transaction, write the bytes to the object store.
    3. Under the lock again, verify the receipt and advance `next_part` and
       `received_size`, unless a concurrent retry already did.

    A replay of an earlier part returns the upload as it stands without
    advancing anything.
    """
    digest = hashlib.sha256(data).hexdigest()
    replay = False
    with db.transaction():
        row = _select(upload_id, user_id, lock=True)
        if row is None:
            raise refuse(404, "NOT_FOUND", "unknown upload")
        if row["status"] != "receiving":
            raise refuse(409, "UPLOAD_CLOSED", "this upload is no longer receiving parts")
        if index > row["next_part"]:
            raise refuse(409, "PART_ORDER", "send the next part first")
        if index < row["next_part"]:
            saved = db.query_one(
                "SELECT sha256, size, verified FROM resume_upload_parts "
                "WHERE upload_id = %s AND part_index = %s",
                (upload_id, index),
            )
            if not saved or saved["sha256"] != digest or saved["size"] != len(data):
                raise refuse(409, "PART_CHANGED", "this part already has different bytes")
            replay = True
        else:
            if row["received_size"] + len(data) > row["size"]:
                raise refuse(409, "SIZE_MISMATCH", "parts exceed the declared file size")
            saved = db.query_one(
                "SELECT sha256, size FROM resume_upload_parts "
                "WHERE upload_id = %s AND part_index = %s",
                (upload_id, index),
            )
            if saved and (saved["sha256"] != digest or saved["size"] != len(data)):
                raise refuse(409, "PART_CHANGED", "this part already has different bytes")
            if not saved:
                db.execute(
                    "INSERT INTO resume_upload_parts (upload_id, part_index, sha256, size) "
                    "VALUES (%s, %s, %s, %s)",
                    (upload_id, index, digest, len(data)),
                )
    # A failed object write leaves a pending receipt. The same bytes can retry.
    BlobPartStore.from_env().put(upload_id, index, data)
    if replay:
        return row
    with db.transaction():
        row = _select(upload_id, user_id, lock=True)
        assert row is not None
        if row["status"] != "receiving":
            raise refuse(409, "UPLOAD_CLOSED", "this upload is no longer receiving parts")
        if index == row["next_part"]:
            db.execute(
                "UPDATE resume_upload_parts SET verified = TRUE "
                "WHERE upload_id = %s AND part_index = %s",
                (upload_id, index),
            )
            row = db.query_one(
                f"UPDATE resume_uploads SET next_part = next_part + 1, "
                f"received_size = received_size + %s WHERE id = %s RETURNING {UPLOAD_COLUMNS}",
                (len(data), upload_id),
            )
            assert row is not None
        return row


def complete(upload_id: uuid.UUID, user_id: int) -> dict:
    """Once every byte is in, ask the worker to read the file (again, after
    a failure); returns the upload as UPLOAD_COLUMNS. Completing an upload
    already processing or ready changes nothing."""
    with db.transaction():
        row = _select(upload_id, user_id, lock=True)
        if row is None:
            raise refuse(404, "NOT_FOUND", "unknown upload")
        if row["status"] in ("receiving", "failed"):
            if row["received_size"] != row["size"]:
                raise refuse(409, "UPLOAD_INCOMPLETE", "send the remaining parts first")
            row = db.query_one(
                f"UPDATE resume_uploads SET status = 'processing', error = NULL WHERE id = %s "
                f"RETURNING {UPLOAD_COLUMNS}",
                (upload_id,),
            )
            queue.enqueue(
                "process_resume_upload",
                {"upload_id": str(upload_id)},
                priority=Priority.INTERACTIVE,
            )
        assert row is not None
        return row


def begin_processing(upload_id: uuid.UUID) -> dict[str, Any] | None:
    """Mark a complete upload as being read, and return what reading it
    needs (`user_id`, `name`, `filename`, `size`, `next_part`); None when it
    is gone or already saved. Raises when its bytes are not all in."""
    row = db.query_one(
        "SELECT user_id, name, filename, size, next_part, received_size, status "
        "FROM resume_uploads WHERE id = %s",
        (upload_id,),
    )
    if row is None or row["status"] == "ready":
        return None
    if row["status"] not in ("processing", "failed") or row["received_size"] != row["size"]:
        raise RuntimeError("resume upload is not complete")
    db.execute(
        "UPDATE resume_uploads SET status = 'processing', error = NULL WHERE id = %s",
        (upload_id,),
    )
    return row


def finish(upload_id: uuid.UUID, upload: dict[str, Any], text_version_id: uuid.UUID) -> None:
    """Save the upload, read into `text_version_id`, as the resume it names,
    and mark it ready. `upload` is what `begin_processing` returned. Refuses
    while PDF uploads are paused, and does nothing to an upload already
    ready."""
    with db.transaction():
        setting = db.query_one(
            "SELECT value FROM app_config WHERE key = 'resume_pdf_uploads_enabled' FOR SHARE"
        )
        if setting is None or setting["value"] is not True:
            raise RuntimeError("PDF uploads are paused")
        lock_owner(upload["user_id"])
        locked = db.query_one(
            "SELECT status FROM resume_uploads WHERE id = %s FOR UPDATE", (upload_id,)
        )
        if locked is None or locked["status"] == "ready":
            return
        resume_id = save_resume(
            upload["user_id"],
            upload["name"],
            text_version_id,
            filename=upload["filename"],
            pdf_upload_id=upload_id,
        )
        db.execute(
            "UPDATE resume_uploads SET status = 'ready', error = NULL, "
            "completed_resume_id = %s WHERE id = %s",
            (resume_id, upload_id),
        )


def fail(upload_id: uuid.UUID, error: str) -> None:
    """Record why reading the upload failed, unless it was saved meanwhile."""
    db.execute(
        "UPDATE resume_uploads SET status = 'failed', error = %s "
        "WHERE id = %s AND status <> 'ready'",
        (error, upload_id),
    )
