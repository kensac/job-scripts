"""The apply queue: unapplied, open postings on the person's board, newest first."""

from __future__ import annotations

from api import db
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import f as f

FILLABLE = "ashby,greenhouse,lever"


def _queue(client, headers, **params):
    response = client.get("/v1/user/apply/queue", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_queue_holds_only_what_is_still_worth_an_application(client, user_headers, f):
    uid = f.user_id_for_subject("test-user")
    older = f.make_job(url="https://jobs.lever.co/acme/1", uploaded_by=uid, comp_min=100000)
    newer = f.make_job(url="https://jobs.ashbyhq.com/acme/2", uploaded_by=uid)
    statused = f.make_job(url="https://jobs.ashbyhq.com/acme/3", uploaded_by=uid)
    hidden = f.make_job(url="https://jobs.ashbyhq.com/acme/4", uploaded_by=uid)
    submitted = f.make_job(url="https://jobs.ashbyhq.com/acme/5", uploaded_by=uid)
    f.make_job(url="https://jobs.ashbyhq.com/acme/6", uploaded_by=uid, active=False)
    f.make_job(url="https://jobs.ashbyhq.com/acme/7", uploaded_by=uid)
    f.make_verdict("https://jobs.ashbyhq.com/acme/7", "closed", "rejected")
    f.make_job(url="https://careers.example.com/8", uploaded_by=uid)
    f.make_job(url="https://jobs.ashbyhq.com/acme/9", uploaded_by=f.make_user())
    db.execute(
        "INSERT INTO user_jobs (user_id, job_id, status, hidden) VALUES (%s, %s, 'Rejected', FALSE),"
        " (%s, %s, NULL, TRUE)",
        (uid, statused, uid, hidden),
    )
    db.execute(
        "INSERT INTO application_fills (user_id, job_id, url, host, fields, submitted_at) "
        "VALUES (%s, %s, 'https://jobs.ashbyhq.com/acme/5/application', 'jobs.ashbyhq.com', "
        "'[]'::jsonb, now())",
        (uid, submitted),
    )

    queue = _queue(client, user_headers, first=10, ats=FILLABLE)

    assert [n["job_id"] for n in queue["nodes"]] == [newer, older]
    assert queue["total_count"] == 2
    assert queue["page_info"]["has_next_page"] is False
    assert queue["filters"] == {"ats": ["ashby", "greenhouse", "lever"]}
    assert queue["nodes"][1]["ats"] == "lever"
    assert queue["nodes"][1]["comp_min"] == 100000
    # Without a narrowing the employer's own careers page is queued too.
    assert _queue(client, user_headers, first=10)["total_count"] == 3


def test_queue_walks_by_cursor_without_repeats(client, user_headers, f):
    uid = f.user_id_for_subject("test-user")
    ids = [f.make_job(url=f"https://jobs.lever.co/acme/{n}", uploaded_by=uid) for n in range(3)]

    first = _queue(client, user_headers, first=2, ats=FILLABLE)
    assert first["page_info"]["has_next_page"] is True
    rest = _queue(
        client, user_headers, first=2, ats=FILLABLE, after=first["page_info"]["end_cursor"]
    )

    walked = [n["job_id"] for n in first["nodes"] + rest["nodes"]]
    assert walked == sorted(ids, reverse=True)
    assert rest["page_info"]["has_next_page"] is False
    assert first["total_count"] == rest["total_count"] == 3


def test_a_cursor_from_another_narrowing_is_refused(client, user_headers, f):
    uid = f.user_id_for_subject("test-user")
    for n in range(2):
        f.make_job(url=f"https://jobs.lever.co/acme/{n}", uploaded_by=uid)
    cursor = _queue(client, user_headers, first=1, ats="lever")["page_info"]["end_cursor"]

    response = client.get(
        "/v1/user/apply/queue",
        headers=user_headers,
        params={"first": 1, "ats": "ashby", "after": cursor},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_CURSOR"


def test_naming_only_unknown_systems_selects_nothing(client, user_headers, f):
    f.make_job(url="https://jobs.lever.co/acme/1", uploaded_by=f.user_id_for_subject("test-user"))

    queue = _queue(client, user_headers, first=5, ats="taleo,mechanize")

    assert queue["nodes"] == []
    assert queue["total_count"] == 0
