"""Pipeline API behavior: applications."""

from __future__ import annotations

import pytest

from api import db
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.pipeline_data import (
    insert_application,
    insert_mail_event,
    insert_message_match,
    insert_takeout_message,
)


def test_summary_and_list_agree_on_every_stage(client, user_headers):
    """The counts endpoint exists so the browser never sums stages itself. It
    only helps if both come from the same derivation."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    for kind in ("acknowledgement", "rejection", "offer"):
        app_id = insert_application(uid, company=f"C{kind}", title="Engineer")
        mid = insert_takeout_message(uid)
        insert_mail_event(mid, kind)
        insert_message_match(mid, app_id)

    summary = client.get("/v1/user/pipeline/summary", headers=user_headers).json()
    assert summary["counts"] == {"acknowledged": 1, "rejected": 1, "offer": 1}
    assert summary["total"] == 3

    listed = client.get(
        "/v1/user/pipeline?include_closed=true&first=500", headers=user_headers
    ).json()
    from collections import Counter

    assert Counter(a["stage"] for a in listed["nodes"]) == summary["counts"]


def test_paging_reports_a_total_over_the_whole_derivation(client, user_headers):
    """Stage cannot be paged in SQL because it does not exist there. The total
    still has to describe every application, not the page."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    for i in range(7):
        insert_application(uid, company=f"Co{i}", title="Engineer")
    body = client.get("/v1/user/pipeline?first=3", headers=user_headers).json()
    assert len(body["nodes"]) == 3
    assert body["total_count"] == 7
    assert body["page_info"]["has_next_page"] is True


def test_the_list_names_its_page_size(client, user_headers):
    """No default page size: the client says how many it shows."""
    assert client.get("/v1/user/pipeline", headers=user_headers).status_code == 422


def test_the_list_is_a_connection_that_walks_every_application_once(client, user_headers):
    """A cursor is the last node's sort key, so following page_info visits
    every application once, in order, and the total describes the whole set."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    made = {insert_application(uid, company=f"Co{i}", title="Engineer") for i in range(7)}
    seen: list[int] = []
    after = None
    while True:
        url = "/v1/user/pipeline?first=3&sort=company&dir=asc"
        if after:
            url += f"&after={after}"
        body = client.get(url, headers=user_headers).json()
        assert body["total_count"] == 7
        seen += [a["id"] for a in body["nodes"]]
        if not body["page_info"]["has_next_page"]:
            assert body["page_info"]["end_cursor"] is None
            break
        after = body["page_info"]["end_cursor"]
    assert len(seen) == 7
    assert set(seen) == made
    companies = [
        db.query_one("SELECT company_name FROM applications WHERE id = %s", (i,))["company_name"]
        for i in seen
    ]
    assert companies == sorted(companies, key=str.lower)


def test_a_cursor_from_another_query_is_refused(client, user_headers):
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    for i in range(3):
        insert_application(uid, company=f"Co{i}", title="Engineer")
    cursor = client.get("/v1/user/pipeline?first=1&sort=company", headers=user_headers).json()[
        "page_info"
    ]["end_cursor"]
    refused = client.get(
        f"/v1/user/pipeline?first=1&sort=title&after={cursor}", headers=user_headers
    )
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "INVALID_CURSOR"


def test_a_rematched_message_is_not_in_force_on_the_old_application(client, user_headers):
    """The bug this test exists for: computing in_force with a window over one
    application's rows makes a message that was rematched AWAY still look
    current on the application it left."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    old_app = insert_application(uid, company="Wrong", title="Engineer")
    new_app = insert_application(uid, company="Right", title="Engineer")
    mid = insert_takeout_message(uid)
    insert_mail_event(mid, "rejection")
    insert_message_match(mid, old_app)
    insert_message_match(mid, new_app)

    detail = client.get(f"/v1/user/pipeline/{old_app}", headers=user_headers).json()
    # The old application shows the message's whole history, including where it
    # went: its own row is superseded, and the row in force points elsewhere.
    # A match that simply vanished would leave nothing to explain the stage.
    mine = [m for m in detail["matches"] if m["application_id"] == old_app]
    assert [m["in_force"] for m in mine] == [False]
    assert any(m["in_force"] and m["application_id"] == new_app for m in detail["matches"])
    assert detail["stage"] == "applied", "a retracted match contributes no events"

    moved = client.get(f"/v1/user/pipeline/{new_app}", headers=user_headers).json()
    assert [m["in_force"] for m in moved["matches"] if m["application_id"] == new_app] == [True]
    assert moved["stage"] == "rejected"


def test_another_users_application_is_not_readable(client, user_headers, other_user_headers):
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    app_id = insert_application(uid, company="Private", title="Engineer")
    assert client.get(f"/v1/user/pipeline/{app_id}", headers=other_user_headers).status_code == 404


def test_an_application_with_no_job_is_a_real_row(client, user_headers):
    """job_id is nullable by design - the posting was never in the catalog and
    never will be. Those must not be hidden."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    insert_application(uid, company="Initech", title="Backend", prov="email")
    body = client.get("/v1/user/pipeline?first=500", headers=user_headers).json()
    assert len(body["nodes"]) == 1
    assert body["nodes"][0]["job_id"] is None
    assert body["nodes"][0]["source_provenance"] == "email"


def test_filters_narrow_the_derivation(client, user_headers):
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    tracked = insert_application(uid, company="Tracked", title="Engineer")
    insert_application(uid, company="Derived", title="Engineer", prov="email")
    mid = insert_takeout_message(uid)
    insert_mail_event(mid, "offer")
    insert_message_match(mid, tracked, method="company_title")

    assert (
        client.get("/v1/user/pipeline?provenance=email&first=500", headers=user_headers).json()[
            "total_count"
        ]
        == 1
    )
    assert (
        client.get("/v1/user/pipeline?stage=offer&first=500", headers=user_headers).json()[
            "total_count"
        ]
        == 1
    )
    assert (
        client.get("/v1/user/pipeline?tier=company_title&first=500", headers=user_headers).json()[
            "total_count"
        ]
        == 1
    )
    assert (
        client.get("/v1/user/pipeline?q=derived&first=500", headers=user_headers).json()[
            "total_count"
        ]
        == 1
    )


def test_detaching_a_message_recomputes_the_stage(client, user_headers):
    """The derived-stage design paying off: the correction is one append and
    nobody restates the stage."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    app_id = insert_application(uid, company="Acme", title="Engineer")
    mid = insert_takeout_message(uid)
    insert_mail_event(mid, "offer")
    insert_message_match(mid, app_id)
    match_id = db.query_one("SELECT id FROM application_matches WHERE message_id = %s", (mid,))[
        "id"
    ]

    assert (
        client.get(f"/v1/user/pipeline/{app_id}", headers=user_headers).json()["stage"] == "offer"
    )

    resp = client.post(
        f"/v1/user/pipeline/{app_id}/matches/{match_id}/detach",
        headers=user_headers,
        json={"note": "not this role"},
    )
    assert resp.status_code == 200

    after = client.get(f"/v1/user/pipeline/{app_id}", headers=user_headers).json()
    assert after["stage"] == "applied"
    assert (
        db.query_one("SELECT count(*) AS n FROM application_matches WHERE message_id = %s", (mid,))[
            "n"
        ]
        == 2
    ), "the wrong match stays in the history; a correction that erases its cause cannot be reviewed"


def test_a_detach_is_undone_by_reattaching(client, user_headers):
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    app_id = insert_application(uid, company="Acme", title="Engineer")
    mid = insert_takeout_message(uid)
    insert_mail_event(mid, "offer")
    insert_message_match(mid, app_id)
    match_id = db.query_one("SELECT id FROM application_matches WHERE message_id = %s", (mid,))[
        "id"
    ]

    client.post(
        f"/v1/user/pipeline/{app_id}/matches/{match_id}/detach", headers=user_headers, json={}
    )
    client.post(
        f"/v1/user/pipeline/{app_id}/matches/{match_id}/reattach", headers=user_headers, json={}
    )
    assert (
        client.get(f"/v1/user/pipeline/{app_id}", headers=user_headers).json()["stage"] == "offer"
    )


@pytest.mark.parametrize("provenance", ["tracker", "apply", "manual"])
def test_only_a_mail_derived_application_can_be_dismissed(client, user_headers, provenance):
    """Each of these exists because the person entered it: on the board, by
    submitting a form, or by assigning mail. Mail evidence did not create it,
    so no mail correction may remove it."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    app_id = insert_application(uid, company="Acme", title="Engineer", prov=provenance)
    resp = client.post(f"/v1/user/pipeline/{app_id}/dismiss", headers=user_headers, json={})
    assert resp.status_code == 409
    assert (
        db.query_one("SELECT dismissed_at FROM applications WHERE id = %s", (app_id,))[
            "dismissed_at"
        ]
        is None
    )


def test_a_dismissed_application_is_counted_not_hidden(client, user_headers):
    """A total that silently shrinks with nothing explaining why is the exact
    failure this system keeps producing."""
    uid = db.query_one("SELECT id FROM users WHERE email = %s", ("user@example.com",))["id"]
    keep = insert_application(uid, company="Real", title="Engineer", prov="email")
    drop = insert_application(uid, company="CMPSC 311", title="LA", prov="email")

    client.post(
        f"/v1/user/pipeline/{drop}/dismiss", headers=user_headers, json={"note": "coursework"}
    )

    summary = client.get("/v1/user/pipeline/summary", headers=user_headers).json()
    assert summary["total"] == 1
    assert summary["dismissed"] == 1

    listed = client.get("/v1/user/pipeline?first=500", headers=user_headers).json()
    assert [a["id"] for a in listed["nodes"]] == [keep]

    review = client.get("/v1/user/pipeline?stage=dismissed&first=500", headers=user_headers).json()
    assert [a["id"] for a in review["nodes"]] == [drop]
    assert review["nodes"][0]["dismissed_reason"] == "coursework"
    # The list carries the unfiltered summary, whatever its own filter.
    assert review["summary"] == summary
    assert listed["summary"] == summary

    client.post(f"/v1/user/pipeline/{drop}/restore", headers=user_headers, json={})
    assert client.get("/v1/user/pipeline/summary", headers=user_headers).json()["dismissed"] == 0
