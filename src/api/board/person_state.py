"""The person-owned state written over a catalog posting."""

from __future__ import annotations

from api import applications, db, events, time_zone

# The legacy row is machine-shaped only when every person-editable field still
# has its exact default. Kept here so migration tasks and live board writers
# classify the same row without importing one task handler from another.
UNTOUCHED = f"""
    (uj.status IS NULL OR uj.status = '') AND {applications.applied_on("uj")} IS NULL
    AND COALESCE(uj.notes, '') = '' AND COALESCE(uj.size, '') = ''
    AND COALESCE(uj.recruiter, '') = '' AND COALESCE(uj.connection1, '') = ''
    AND COALESCE(uj.connection2, '') = '' AND COALESCE(uj.documents, '') = ''
    AND NOT uj.hidden
"""

# A row a person acted on: stamped by a person write, or carrying a value only
# a person sets. A legacy all-default unstamped row is working-set membership
# (phase 2b), not this.
PERSON_STATE = f"(uj.person_touched_at IS NOT NULL OR NOT ({UNTOUCHED}))"


def board_row(user_id: int, job_id: int) -> dict:
    """The status, applied day and hidden flag of one board row as they now
    stand: what an open board is told when the row changes."""
    return (
        db.query_one(
            f"SELECT uj.status, {applications.applied_on('uj')} AS date_applied, uj.hidden "
            "FROM user_jobs uj WHERE uj.user_id = %s AND uj.job_id = %s",
            (user_id, job_id),
        )
        or {}
    )


def board_rows(user_id: int, job_ids: list[int]) -> dict[int, dict]:
    """board_row for many rows in one read, keyed by job id. A row that does
    not exist is absent."""
    rows = db.query(
        f"SELECT uj.job_id, uj.status, {applications.applied_on('uj')} AS date_applied, "
        "uj.hidden FROM user_jobs uj WHERE uj.user_id = %s AND uj.job_id = ANY(%s)",
        (user_id, job_ids),
    )
    return {r.pop("job_id"): r for r in rows}


def track_board_row(user_id: int, job_id: int) -> dict:
    """Record tracking intent without changing application status or dates."""
    db.execute(
        "INSERT INTO user_jobs (user_id, job_id, person_touched_at) VALUES (%s, %s, now()) "
        "ON CONFLICT (user_id, job_id) DO UPDATE SET person_touched_at = now(), updated_at = now()",
        (user_id, job_id),
    )
    return board_row(user_id, job_id)


def touchable_job_ids(user_id: int, job_ids: list[int]) -> set[int]:
    """The ids this user may write a board row for.

    Pinning an unsubscribed job by patching it is a deliberate feature (the
    "watching" case). But a user_jobs row IS a visibility grant - visibility.FULL
    trusts a row the person acted on unconditionally - so an unrestricted pin
    launders around every other gate: pin, then read the job's cached page
    through /detail. The public catalog is fine to pin; another user's
    private upload is not, and that is the only distinction that matters.
    """
    rows = db.query(
        "SELECT id FROM jobs WHERE id = ANY(%s) "
        "AND id NOT IN (SELECT job_id FROM posting_uploads WHERE uploaded_by <> %s)",
        (job_ids, user_id),
    )
    return {row["id"] for row in rows}


def write_board_row(user_id: int, job_id: int, patch: dict, *, publish: bool = True) -> dict:
    """Applies one patch to one board row; returns what it filled in itself.
    publish=False is for a bulk caller that will publish once for all its
    rows: the per-row publish is a synchronous post, and the bulk endpoint
    exists so a large selection is one request."""
    fields = dict(patch)
    # The applied day belongs to the application, not to the board row.
    day_given = "date_applied" in fields
    day = fields.pop("date_applied", None)
    autofilled = {}
    insert_columns = "".join(f", {key}" for key in fields)
    insert_values = "".join(f", %({key})s" for key in fields)
    update_assignments = "".join(f"{key} = %({key})s, " for key in fields)
    # One transaction from reading the old status to writing the new one: the
    # history row stands or falls with the write it records, and the row lock
    # makes a concurrent writer wait and then read the status this one left.
    with db.transaction():
        if "status" in fields:
            # A row that does not exist yet has nothing to lock, so it is
            # made first; a concurrent writer waits on its key instead.
            db.execute(
                "INSERT INTO user_jobs (user_id, job_id) VALUES (%s, %s) "
                "ON CONFLICT (user_id, job_id) DO NOTHING",
                (user_id, job_id),
            )
            existing = db.query_one(
                "SELECT status FROM user_jobs WHERE user_id = %s AND job_id = %s FOR UPDATE",
                (user_id, job_id),
            )
            old_status = existing["status"] if existing else None
            if (old_status or "") != (fields["status"] or ""):
                db.execute(
                    "INSERT INTO user_job_history (user_id, job_id, old_status, new_status) "
                    "VALUES (%s, %s, %s, %s)",
                    (user_id, job_id, old_status, fields["status"]),
                )
        # Moving a row into an applied status dates its application once, so
        # nobody has to fill the day in by hand.
        if fields.get("status") in applications.APPLIED_STATUSES and not day_given:
            if applications.board_day(user_id, job_id) is None:
                # The instance's day, never the container's: date.today()
                # follows whatever TZ a host happens to set, and UTC dates
                # an evening application tomorrow for anyone west of it.
                day = time_zone.today()
                day_given = True
                autofilled["date_applied"] = day.isoformat()
        written = db.query_one(
            f"""
            INSERT INTO user_jobs (user_id, job_id, person_touched_at{insert_columns})
            VALUES (%(uid)s, %(jid)s, now(){insert_values})
            ON CONFLICT (user_id, job_id) DO UPDATE SET
                {update_assignments}person_touched_at = now(), updated_at = now()
            RETURNING status
            """,
            {"uid": user_id, "jid": job_id, **fields},
        )
        # A day the person gave, or a row moving into an applied status, is
        # the person saying they applied, and the application is recorded
        # with it, not by a sweep. Clearing the day keeps the application.
        if day_given and day is not None:
            applications.from_board(user_id, job_id, day, set_date=True)
        else:
            if day_given:
                applications.clear_board_day(user_id, job_id)
            if written and written["status"] in applications.APPLIED_STATUSES:
                applications.from_board(user_id, job_id, None, set_date=False)
    # Every path that writes a board row ends here, so this is the one place
    # an open board learns of the change without a reload.
    if publish:
        events.publish_board_row(user_id, job_id)
    return autofilled


def move_board_row(user_id: int, job_id: int, status: str) -> bool:
    """Moves a board row the person already has to `status`, as
    write_board_row does; False, writing nothing, when there is none.

    For evidence that may move a row but never puts a posting on a board: an
    accepted mail proposal. An application keeps its job_id after the board
    row is deleted, so a posting does not mean a row. The row is locked from
    the check to the write, so a concurrent delete cannot let the write
    create it again."""
    with db.transaction():
        if (
            db.query_one(
                "SELECT 1 FROM user_jobs WHERE user_id = %s AND job_id = %s FOR UPDATE",
                (user_id, job_id),
            )
            is None
        ):
            return False
        write_board_row(user_id, job_id, {"status": status})
    return True
