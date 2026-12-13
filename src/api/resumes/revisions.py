"""Every write to a person's resumes, each keeping the resume it replaces.

A resume is saved under a name, renamed, given new text, or deleted only
here. Each write locks the person's user row first, so two writes to their
resumes run one after the other, and copies the resume as it was into
`user_resume_revisions` before changing it.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass

from api import db
from api.problem import refuse
from api.resumes.text_versions import complete_version, lock_version

# A resume as the library lists it; `text` is fetched in parts from its own
# route, so it is empty here.
RESUME_COLUMNS = (
    "id, name, filename, (SELECT chars FROM resume_text_versions "
    "WHERE id = text_version_id AND ready) AS chars, ''::text AS text, text_version_id, "
    "(pdf_upload_id IS NOT NULL) AS has_pdf, "
    "created_at, updated_at"
)


@dataclass(frozen=True)
class ResumeText:
    """The text a resume has after `replace_text`: its length, its parts, and
    when the resume last changed."""

    chars: int
    part_count: int
    updated_at: datetime.datetime


def lock_owner(user_id: int) -> None:
    """Lock the person's user row for the transaction, so two writes to their
    resumes (a save under a taken name, a rename) run one after the other."""
    db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def _archive(resume_id: int, user_id: int) -> None:
    """Copy the resume as it is now into its revisions, before a write
    replaces its name, file or text."""
    db.execute(
        """INSERT INTO user_resume_revisions
           (user_id, resume_id, name, filename, pdf_upload_id, text_version_id)
           SELECT user_id, id, name, filename, pdf_upload_id, text_version_id
             FROM user_resumes WHERE id = %s AND user_id = %s""",
        (resume_id, user_id),
    )


def _owned(resume_id: int, user_id: int) -> dict:
    row = db.query_one(
        "SELECT id, text_version_id, updated_at FROM user_resumes WHERE id = %s AND user_id = %s",
        (resume_id, user_id),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown resume")
    return row


def save_resume(
    user_id: int,
    name: str,
    text_version_id: uuid.UUID,
    *,
    filename: str | None = None,
    pdf_upload_id: uuid.UUID | None = None,
) -> int:
    """Save a resume under `name`, replacing the one already there (kept as a
    revision), and return its id. Without a file, a replaced resume loses
    the one it had. Runs inside the caller's transaction, which holds
    `lock_owner`."""
    old = db.query_one(
        "SELECT id FROM user_resumes WHERE user_id = %s AND name = %s",
        (user_id, name),
    )
    if old is not None:
        _archive(old["id"], user_id)
    saved = db.query_one(
        """INSERT INTO user_resumes
           (user_id, name, filename, pdf_upload_id, text_version_id)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (user_id, name) DO UPDATE SET
               filename = EXCLUDED.filename,
               pdf_upload_id = EXCLUDED.pdf_upload_id,
               text_version_id = EXCLUDED.text_version_id, updated_at = now()
           RETURNING id""",
        (user_id, name, filename, pdf_upload_id, text_version_id),
    )
    assert saved is not None
    return saved["id"]


def save_sent_text(
    user_id: int, name: str, version_id: uuid.UUID, part_count: int, chars: int
) -> int:
    """Complete a text version the client sent and save it as the resume
    `name`; returns the resume's id. Completing the same version again
    returns the resume it was saved as."""
    with db.transaction():
        lock_owner(user_id)
        version = lock_version(version_id, user_id)
        if version is None:
            raise refuse(404, "NOT_FOUND", "unknown text version")
        if version["ready"]:
            current = db.query_one(
                "SELECT id FROM user_resumes WHERE user_id = %s AND text_version_id = %s",
                (user_id, version_id),
            )
            if current is None:
                raise refuse(409, "VERSION_COMPLETE", "this text version was already saved")
            return current["id"]
        complete_version(version_id, part_count, chars)
        return save_resume(user_id, name, version_id)


def replace_text(
    resume_id: int,
    user_id: int,
    version_id: uuid.UUID,
    part_count: int,
    chars: int,
    base_updated_at: datetime.datetime,
) -> ResumeText:
    """Complete a text version the client sent and make it the resume's
    text, if the resume is still as the client read it at
    `base_updated_at`. Completing the version it already has returns the
    resume as it stands."""
    with db.transaction():
        lock_owner(user_id)
        row = _owned(resume_id, user_id)
        version = lock_version(version_id, user_id)
        if version is None:
            raise refuse(404, "NOT_FOUND", "unknown text version")
        if version["ready"] and row["text_version_id"] == version_id:
            return ResumeText(version["chars"], version["part_count"], row["updated_at"])
        if version["ready"] or row["updated_at"] != base_updated_at:
            raise refuse(409, "RESUME_CHANGED", "reload the resume before saving")
        complete_version(version_id, part_count, chars)
        _archive(resume_id, user_id)
        updated = db.query_one(
            "UPDATE user_resumes SET text_version_id = %s, updated_at = now() "
            "WHERE id = %s RETURNING updated_at",
            (version_id, resume_id),
        )
        assert updated is not None
        return ResumeText(chars, part_count, updated["updated_at"])


def rename(resume_id: int, user_id: int, name: str) -> dict:
    """Rename the resume, refusing a name another of the person's resumes
    has; returns it as RESUME_COLUMNS."""
    with db.transaction():
        lock_owner(user_id)
        _owned(resume_id, user_id)
        occupied = db.query_one(
            "SELECT id FROM user_resumes WHERE user_id = %s AND name = %s",
            (user_id, name),
        )
        if occupied is not None and occupied["id"] != resume_id:
            raise refuse(409, "NAME_EXISTS", "another resume has that name")
        _archive(resume_id, user_id)
        row = db.query_one(
            f"""
        UPDATE user_resumes
           SET name = %s, updated_at = now()
         WHERE id = %s AND user_id = %s
        RETURNING {RESUME_COLUMNS}
        """,
            (name, resume_id, user_id),
        )
    assert row is not None
    return row


def delete(resume_id: int, user_id: int) -> None:
    """Delete the resume, keeping it as a revision."""
    with db.transaction():
        lock_owner(user_id)
        _owned(resume_id, user_id)
        _archive(resume_id, user_id)
        row = db.query_one(
            "DELETE FROM user_resumes WHERE id = %s AND user_id = %s RETURNING id",
            (resume_id, user_id),
        )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown resume")
