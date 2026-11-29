"""Keep the previous resume before a write replaces it."""

from __future__ import annotations

from api import db


def lock_owner(user_id: int) -> None:
    """Lock the person's user row for the transaction, so two writes to their
    resumes (a save under a taken name, a rename) run one after the other."""
    db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def archive_resume(resume_id: int, user_id: int) -> None:
    """Copy the resume as it is now into its revisions, before a write
    replaces its name, file or text."""
    db.execute(
        """INSERT INTO user_resume_revisions
           (user_id, resume_id, name, filename, pdf_upload_id, text_version_id)
           SELECT user_id, id, name, filename, pdf_upload_id, text_version_id
             FROM user_resumes WHERE id = %s AND user_id = %s""",
        (resume_id, user_id),
    )
