"""A board row's status history is written with the status it records."""

from __future__ import annotations

import threading
import time

import pytest

from api import db
from api.board.person_state import write_board_row
from api.mail import applications
from core.pool import pool
from tests.factories import f as f
from tests.job_board_support import insert_job


def _history(user_id: int, job_id: int) -> list[tuple[str | None, str]]:
    rows = db.query(
        "SELECT old_status, new_status FROM user_job_history "
        "WHERE user_id = %s AND job_id = %s ORDER BY id",
        (user_id, job_id),
    )
    return [(r["old_status"], r["new_status"]) for r in rows]


def test_a_write_that_fails_records_no_history(f, monkeypatch):
    uid = f.make_user()
    jid = insert_job("src-hist", "https://x.test/hist-fails")

    def fails(*_args, **_kwargs):
        raise RuntimeError("application write failed")

    monkeypatch.setattr(applications, "from_board", fails)

    with pytest.raises(RuntimeError):
        write_board_row(uid, jid, {"status": "Application Submitted"}, publish=False)

    assert _history(uid, jid) == []
    assert (
        db.query_one("SELECT 1 FROM user_jobs WHERE user_id = %s AND job_id = %s", (uid, jid))
        is None
    )


def test_a_concurrent_write_records_the_status_it_replaced(f):
    """A second transaction moves the row to Interview and holds it; the
    writer must record Interview as the status it replaced, not the Saved it
    would read past the uncommitted change."""
    uid = f.make_user()
    jid = insert_job("src-hist", "https://x.test/hist-race")
    db.execute(
        "INSERT INTO user_jobs (user_id, job_id, status) VALUES (%s, %s, 'Saved')", (uid, jid)
    )
    failures: list[BaseException] = []

    def run() -> None:
        try:
            write_board_row(uid, jid, {"status": "Rejected"}, publish=False)
        except BaseException as exc:
            failures.append(exc)

    writer = threading.Thread(target=run)
    with pool.connection() as holder:
        holder.execute(
            "UPDATE user_jobs SET status = 'Interview' WHERE user_id = %s AND job_id = %s",
            (uid, jid),
        )
        writer.start()
        deadline = time.monotonic() + 10
        while not db.query_one(
            "SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
            (holder.info.backend_pid,),
        ):
            assert writer.is_alive(), f"the writer finished without waiting: {failures}"
            assert time.monotonic() < deadline, "the writer never waited on the held row"
            time.sleep(0.02)
    writer.join(10)
    assert not writer.is_alive()
    assert not failures

    assert _history(uid, jid) == [("Interview", "Rejected")]
