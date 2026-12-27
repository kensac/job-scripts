"""An admin closes a posting for everyone: a closed verdict row, the same
thing the closed check writes, so it leaves every board on the next read and
the report about it says so."""

from __future__ import annotations

from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import subscribe, user_id_for_subject
from tests.job_board_support import board_job_ids, insert_job, pass_closed_check


def test_closing_a_reported_posting_removes_it_from_the_board(client, user_headers, admin_headers):
    uid = user_id_for_subject("test-user")
    jid = insert_job("src-cl", "https://x.test/cl1", company="Pools R Us", title="Engineer")
    subscribe(uid, "src-cl")
    pass_closed_check("https://x.test/cl1")
    assert jid in board_job_ids(client.get("/v1/user/jobs", headers=user_headers).json())
    r = client.post(
        f"/v1/user/jobs/{jid}/report",
        json={"kind": "other", "message": "pool rental"},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text

    reports = client.get("/v1/admin/reports", headers=admin_headers).json()
    assert reports["can_close_posting"] is True
    row = next(x for x in reports["rows"] if x["job_id"] == jid)
    assert row["posting_closed"] is False

    r = client.post(
        f"/v1/admin/jobs/{jid}/close", json={"reason": "not a job"}, headers=admin_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["posting_closed"] is True and "not a job" in r.json()["reason"]
    assert jid not in board_job_ids(client.get("/v1/user/jobs", headers=user_headers).json())
    row = next(
        x
        for x in client.get("/v1/admin/reports", headers=admin_headers).json()["rows"]
        if x["job_id"] == jid
    )
    assert row["posting_closed"] is True
    assert (
        client.post("/v1/admin/jobs/999999/close", json={}, headers=admin_headers).status_code
        == 404
    )


def test_a_second_answer_does_not_overwrite_the_first(client, user_headers, admin_headers):
    jid = insert_job("src-cl", "https://x.test/cl2", company="Pools R Us", title="Engineer")
    subscribe(user_id_for_subject("test-user"), "src-cl")
    pass_closed_check("https://x.test/cl2")
    filed = client.post(
        f"/v1/user/jobs/{jid}/report",
        json={"kind": "other", "message": "pool rental"},
        headers=user_headers,
    )
    assert filed.status_code == 200, filed.text
    [report] = client.get("/v1/admin/reports", headers=admin_headers).json()["rows"]
    resolve = f"/v1/admin/reports/{report['id']}/resolve"

    done = client.post(
        resolve, json={"action": "resolved", "note": "closed it"}, headers=admin_headers
    )
    assert done.json() == {"id": report["id"], "status": "resolved"}

    again = client.post(resolve, json={"action": "dismissed"}, headers=admin_headers)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "ALREADY_ANSWERED"
    [kept] = client.get(
        "/v1/admin/reports", params={"status": "all"}, headers=admin_headers
    ).json()["rows"]
    assert (kept["status"], kept["resolution_note"]) == ("resolved", "closed it")
    unknown = client.post(
        "/v1/admin/reports/999999/resolve", json={"action": "resolved"}, headers=admin_headers
    )
    assert unknown.status_code == 404
