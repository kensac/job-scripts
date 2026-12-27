"""A selection on the board is one request, not one request per row."""

from __future__ import annotations

from api import applications, db
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job
from tests.factories.users import user_id_for_subject


def _rows(uid: int) -> dict[int, dict]:
    return {
        r["job_id"]: r
        for r in db.query(
            f"SELECT uj.job_id, uj.status, {applications.applied_on('uj')} AS date_applied, "
            "uj.notes FROM user_jobs uj WHERE uj.user_id = %s",
            (uid,),
        )
    }


def test_bulk_patch_applies_one_patch_to_every_selected_row(client, user_headers):
    uid = user_id_for_subject("test-user")
    ids = [make_job(url=f"https://x.test/{i}") for i in range(3)]
    status = "Application Submitted"
    r = client.patch(
        "/v1/user/jobs",
        json={"job_ids": ids, "patch": {"status": status, "notes": "batch"}},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 3
    rows = _rows(uid)
    assert all(rows[i]["status"] == status and rows[i]["notes"] == "batch" for i in ids)
    # Setting a status dates the application once, as the single-row write does.
    assert all(rows[i]["date_applied"] is not None for i in ids)
    history = db.query(
        "SELECT job_id, new_status FROM user_job_history WHERE user_id = %s ORDER BY job_id",
        (uid,),
    )
    assert [(h["job_id"], h["new_status"]) for h in history] == [(i, status) for i in ids]


def test_bulk_patch_skips_what_the_caller_may_not_touch_and_refuses_an_empty_patch(
    client, user_headers, other_user_headers
):
    uid = user_id_for_subject("test-user")
    mine = make_job(url="https://x.test/mine")
    other = db.query_one("SELECT id FROM users WHERE sub != 'test-user' ORDER BY id LIMIT 1")
    assert other is not None
    private = make_job(url="https://x.test/private", uploaded_by=other["id"])
    r = client.patch(
        "/v1/user/jobs",
        json={"job_ids": [mine, private, mine, 999999, private], "patch": {"status": "applied"}},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text
    # An id sent twice is one row.
    assert r.json()["updated"] == 1 and r.json()["skipped"] == [private, 999999]
    assert set(_rows(uid)) == {mine}

    r = client.patch("/v1/user/jobs", json={"job_ids": [mine], "patch": {}}, headers=user_headers)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "EMPTY_PATCH"


def test_bulk_delete_drops_only_the_callers_rows(client, user_headers, other_user_headers):
    uid = user_id_for_subject("test-user")
    ids = [make_job(url=f"https://x.test/d{i}") for i in range(2)]
    for i in ids:
        client.patch(f"/v1/user/jobs/{i}", json={"notes": "keep"}, headers=user_headers)
        client.patch(f"/v1/user/jobs/{i}", json={"notes": "theirs"}, headers=other_user_headers)
    r = client.request(
        "DELETE", "/v1/user/jobs", json={"job_ids": [*ids, 999999]}, headers=user_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == 2
    assert _rows(uid) == {}
    assert db.query_one("SELECT count(*) AS n FROM user_jobs")["n"] == 2
