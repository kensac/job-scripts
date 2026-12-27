"""The daily digest announces postings that newly became visible (phase 2b)."""

from __future__ import annotations

import pytest

from api import db, instance, outbound_mail
from tasks import digests
from tests.factories.jobs import make_job
from tests.factories.tasks import make_task
from tests.factories.users import make_user


@pytest.mark.asyncio
async def test_digest_announces_new_board_members_not_new_working_set_rows(monkeypatch):
    sent: list[tuple[str, list[dict]]] = []
    monkeypatch.setattr(outbound_mail, "missing", list)
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test")
    monkeypatch.setattr(
        outbound_mail, "send_digest", lambda to, rows, token: sent.append((to, rows))
    )

    uid = make_user(email="digest@example.test")
    db.execute(
        "INSERT INTO user_settings (user_id, email_digest, last_digest_at) "
        "VALUES (%s, true, now() - interval '1 hour')",
        (uid,),
    )
    joined = make_job(title="Joined since the last digest")
    earlier = make_job(title="Joined before the last digest")
    picked = make_job(title="Picked by a filter, not visible")
    db.execute(
        "INSERT INTO board_visible (user_id, job_id, computed_at) VALUES "
        "(%s, %s, now()), (%s, %s, now() - interval '2 hours')",
        (uid, joined, uid, earlier),
    )
    db.execute("INSERT INTO user_jobs (user_id, job_id) VALUES (%s, %s)", (uid, picked))
    db.execute("INSERT INTO user_job_working_set (user_id, job_id) VALUES (%s, %s)", (uid, picked))

    task_id = make_task("send_digests", {}, status="running")
    await digests.handle_send_digests(task_id, {})

    assert [(to, [r["title"] for r in rows]) for to, rows in sent] == [
        ("digest@example.test", ["Joined since the last digest"])
    ]
    stamped = db.query_one(
        "SELECT last_digest_at > now() - interval '1 minute' AS fresh "
        "FROM user_settings WHERE user_id = %s",
        (uid,),
    )
    assert stamped == {"fresh": True}


@pytest.mark.asyncio
async def test_a_posting_that_joins_while_a_digest_is_sent_is_in_the_next_one(monkeypatch):
    """The digest is marked sent through the newest posting it announced. A
    posting that joined the board after the digest read it and before the
    mail went out is announced by the next digest."""
    sent: list[list[str]] = []
    monkeypatch.setattr(outbound_mail, "missing", list)
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test")
    uid = make_user(email="digest@example.test")
    db.execute(
        "INSERT INTO user_settings (user_id, email_digest, last_digest_at) "
        "VALUES (%s, true, now() - interval '1 hour')",
        (uid,),
    )
    first = make_job(title="Joined before the digest read the board")
    during = make_job(title="Joined while the digest was sent")
    db.execute(
        "INSERT INTO board_visible (user_id, job_id, computed_at) "
        "VALUES (%s, %s, now() - interval '30 minutes')",
        (uid, first),
    )

    def send(to: str, rows: list[dict], token: str) -> None:
        if not sent:
            db.execute(
                "INSERT INTO board_visible (user_id, job_id, computed_at) "
                "VALUES (%s, %s, now() - interval '10 minutes')",
                (uid, during),
            )
        sent.append([r["title"] for r in rows])

    monkeypatch.setattr(outbound_mail, "send_digest", send)

    for _ in range(2):
        await digests.handle_send_digests(make_task("send_digests", {}, status="running"), {})

    assert sent == [
        ["Joined before the digest read the board"],
        ["Joined while the digest was sent"],
    ]


@pytest.mark.asyncio
async def test_an_instance_without_a_url_sends_no_digest_and_says_why(monkeypatch):
    """A digest is its board and unsubscribe links; with nowhere to point them
    the task sends nothing and names the variable to set."""
    sent: list[str] = []
    monkeypatch.setattr(outbound_mail, "missing", list)
    monkeypatch.setattr(instance, "PUBLIC_URL", None)
    monkeypatch.setattr(outbound_mail, "send_digest", lambda to, rows, token: sent.append(to))
    uid = make_user(email="digest@example.test")
    db.execute("INSERT INTO user_settings (user_id, email_digest) VALUES (%s, true)", (uid,))
    db.execute(
        "INSERT INTO board_visible (user_id, job_id, computed_at) VALUES (%s, %s, now())",
        (uid, make_job(title="Would be announced")),
    )

    task_id = make_task("send_digests", {}, status="running")
    await digests.handle_send_digests(task_id, {})

    assert sent == []
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))
    assert progress is not None
    assert "JOBTRACKER_PUBLIC_URL" in progress["progress"]["label"]
