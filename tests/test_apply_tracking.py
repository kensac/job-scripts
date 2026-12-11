import datetime

from api import applications, db
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job
from tests.factories.users import make_board_row, make_user
from tests.factories.verdicts import make_verdict

URL = "https://jobs.ashbyhq.com/ivo-inc/b31e7195-37dd-4631-8648-422cecbb3f83/application?utm_source=Otta"


def open_fill(client, headers):
    result = client.post(
        "/v1/user/apply/resolve",
        headers=headers,
        json={"url": URL, "fields": [{"key": "name", "label": "Name", "kind": "text"}]},
    )
    assert result.status_code == 200, result.text
    return result.json()["fill_id"]


def test_completed_fill_tracks_once_without_claiming_submission(client, user_headers):
    fill_id = open_fill(client, user_headers)
    response = client.post(f"/v1/user/apply/fills/{fill_id}/track", headers=user_headers)
    assert response.status_code == 200, response.text
    job_id = response.json()["job_id"]
    assert response.json()["url"] == URL.split("/application")[0]
    repeat = client.post(f"/v1/user/apply/fills/{fill_id}/track", headers=user_headers)
    assert repeat.json()["job_id"] == job_id
    row = db.query_one(
        "SELECT user_id, status, person_touched_at FROM user_jobs WHERE job_id=%s", (job_id,)
    )
    assert row["status"] is None and applications.board_day(row["user_id"], job_id) is None
    assert row["person_touched_at"] is not None
    assert db.query_one("SELECT count(*) AS n FROM tasks WHERE kind='extract_upload'")["n"] == 1
    assert (
        db.query_one("SELECT job_id FROM application_fills WHERE id=%s", (fill_id,))["job_id"]
        == job_id
    )


def test_context_and_repeated_fill_preserve_existing_application(client, user_headers):
    job_id = make_job(url=URL.split("/application")[0])
    uid = db.query_one("SELECT id FROM users WHERE email='user@example.com'")["id"]
    make_board_row(uid, job_id, status="Application Submitted")
    db.execute(
        "UPDATE user_jobs SET notes='keep this' WHERE user_id=%s AND job_id=%s",
        (uid, job_id),
    )
    applications.from_board(uid, job_id, datetime.date(2026, 9, 1), set_date=True)
    context = client.get("/v1/user/apply/context", headers=user_headers, params={"url": URL}).json()
    assert context["job"]["status"] == "Application Submitted"
    assert context["job"]["date_applied"] == "2026-09-01"
    fill_id = open_fill(client, user_headers)
    assert (
        client.post(f"/v1/user/apply/fills/{fill_id}/track", headers=user_headers).status_code
        == 200
    )
    row = db.query_one(
        "SELECT status, notes FROM user_jobs WHERE user_id=%s AND job_id=%s",
        (uid, job_id),
    )
    assert row == {"status": "Application Submitted", "notes": "keep this"}
    assert applications.board_day(uid, job_id) == datetime.date(2026, 9, 1)


def test_tracking_rejects_another_users_fill(client, user_headers, other_user_headers):
    fill_id = open_fill(client, user_headers)
    response = client.post(f"/v1/user/apply/fills/{fill_id}/track", headers=other_user_headers)
    assert response.status_code == 404
    assert db.query_one("SELECT count(*) AS n FROM jobs")["n"] == 0


def test_tracking_and_context_do_not_grant_another_users_private_upload(client, user_headers):
    other = make_user()
    job_id = make_job(url=URL.split("/application")[0], uploaded_by=other)
    fill_id = open_fill(client, user_headers)
    response = client.post(f"/v1/user/apply/fills/{fill_id}/track", headers=user_headers)
    assert response.status_code == 403
    assert db.query_one("SELECT count(*) AS n FROM user_jobs WHERE job_id=%s", (job_id,))["n"] == 0
    context = client.get("/v1/user/apply/context", headers=user_headers, params={"url": URL})
    assert context.json()["job"] is None


def test_context_carries_the_postings_facts(client, user_headers):
    posting = URL.split("/application")[0]
    make_job(url=posting, comp_min=120000, comp_max=150000)
    db.execute(
        "UPDATE jobs SET locations = ARRAY['New York, NY'], date_posted = '2026-11-20' "
        "WHERE url = %s",
        (posting,),
    )
    make_verdict(posting, "closed", "rejected")

    context = client.get("/v1/user/apply/context", headers=user_headers, params={"url": URL})
    job = context.json()["job"]

    assert job["locations"] == ["New York, NY"]
    assert job["date_posted"].startswith("2026-11-20")
    assert (job["comp_min"], job["comp_max"]) == (120000, 150000)
    assert job["closed_verdict"] == "closed"
