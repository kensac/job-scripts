from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from api import db

SERVICE_TOKEN = os.environ["JOBTRACKER_SERVICE_TOKEN"]


def _headers(sub: str, email: str, groups: list) -> dict:
    return {
        "X-Service-Token": SERVICE_TOKEN,
        "X-User-Sub": sub,
        "X-User-Email": email,
        "X-User-Name": sub,
        "X-User-Groups": ",".join(groups),
    }


def _bootstrap(client, sub: str, groups=("jobtracker-users-internal",)) -> dict:
    headers = _headers(sub, f"{sub}@example.com", list(groups))
    resp = client.post("/v1/users/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    return headers


def test_admin_route_forbidden_for_regular_user(client, user_headers):
    resp = client.get("/v1/admin/users", params={"first": 50}, headers=user_headers)
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "FORBIDDEN"


def test_admin_users_are_a_connection(client, admin_headers):
    _bootstrap(client, "user-a")
    _bootstrap(client, "user-b")

    page1 = client.get("/v1/admin/users", params={"first": 2}, headers=admin_headers)
    data1 = page1.json()
    assert len(data1["nodes"]) == 2
    assert data1["page_info"]["has_next_page"] is True
    assert data1["total_count"] == 3

    page2 = client.get(
        "/v1/admin/users",
        params={"first": 2, "after": data1["page_info"]["end_cursor"]},
        headers=admin_headers,
    )
    data2 = page2.json()
    assert len(data2["nodes"]) == 1
    assert data2["page_info"]["has_next_page"] is False
    assert {u["id"] for u in data1["nodes"] + data2["nodes"]} == {
        r["id"] for r in db.query("SELECT id FROM users")
    }

    # The deployed admin pages still page by offset until they read the
    # connection; the same order serves them.
    legacy = client.get(
        "/v1/admin/users", params={"limit": 2, "offset": 2}, headers=admin_headers
    ).json()
    assert [u["id"] for u in legacy["users"]] == [u["id"] for u in data2["nodes"]]
    assert legacy["has_more"] is False


def test_every_users_sort_walks_the_same_rows_as_one_read(client, admin_headers, f):
    """Page by page through cursors, each order returns exactly the rows a
    single read returns, with a NULL name and tied counts among them."""
    f.make_user(email="b@test.invalid")
    f.make_user(email="A@test.invalid")
    f.make_user(email="c@test.invalid")
    db.execute("UPDATE users SET name = NULL WHERE email = 'c@test.invalid'")
    for sort, dir in (
        ("name", "asc"),
        ("name", "desc"),
        ("email", "asc"),
        ("sources,email", "desc,desc"),
        ("last_seen_at", "desc"),
    ):
        params = {"sort": sort, "dir": dir}
        whole = client.get(
            "/v1/admin/users", params={**params, "first": 50}, headers=admin_headers
        ).json()["nodes"]
        walked, after = [], None
        while True:
            body = client.get(
                "/v1/admin/users",
                params={**params, "first": 1, **({"after": after} if after else {})},
                headers=admin_headers,
            ).json()
            walked += body["nodes"]
            if not body["page_info"]["has_next_page"]:
                break
            after = body["page_info"]["end_cursor"]
        # Ids, not whole rows: each request moves the admin's own last_seen_at.
        assert [u["id"] for u in walked] == [u["id"] for u in whole], (sort, dir)
        assert len(walked) == len(whole) >= 3


def test_admin_signups_toggle_blocks_new_but_not_existing(client, admin_headers, user_headers):
    toggled = client.put(
        "/v1/admin/config/signups_enabled", json={"value": False}, headers=admin_headers
    )
    assert toggled.status_code == 200

    new_headers = _headers("brand-new-user", "new@example.com", ["jobtracker-users-public"])
    blocked = client.post("/v1/users/bootstrap", headers=new_headers)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "SIGNUPS_DISABLED"

    # an already-registered user (created by the user_headers fixture before
    # the toggle) is unaffected.
    still_ok = client.post("/v1/users/bootstrap", headers=user_headers)
    assert still_ok.status_code == 200


def test_closed_signups_admit_the_configured_admin_groups(client, admin_headers, monkeypatch):
    from api import auth

    client.put("/v1/admin/config/signups_enabled", json={"value": False}, headers=admin_headers)
    monkeypatch.setattr(auth, "ADMIN_GROUPS", frozenset({"ops"}))
    renamed = client.post(
        "/v1/users/bootstrap", headers=_headers("ops-admin", "ops@example.com", ["ops"])
    )
    assert renamed.status_code == 200
    stale = client.post(
        "/v1/users/bootstrap",
        headers=_headers("old-admin", "old@example.com", ["infra-admins"]),
    )
    assert stale.status_code == 403


def test_seeded_defaults_name_the_configured_admin_groups():
    # The seeds are computed at import, so a fresh interpreter reads the
    # renamed groups. Nothing seeds or allows 'infra-admins' once it is renamed.
    probe = (
        "from api import db; from api.config import CONFIG_KEYS; "
        "print(db._GROUP_BUDGET_SEED, CONFIG_KEYS['gmail_connect_groups'].default)"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe],
        env={
            **os.environ,
            "JOBTRACKER_ADMIN_GROUPS": "staff,ops",
            "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src"),
        },
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.strip() == (
        "[('ops', None), ('staff', None), ('jobtracker-users-internal', 5000000)] ['ops', 'staff']"
    )


def test_admin_group_budgets_roundtrip(client, admin_headers):
    put = client.put(
        "/v1/admin/group-budgets/test-group",
        json={"weekly_token_budget": 12345, "allowed_models": ["gpt-5-nano"]},
        headers=admin_headers,
    )
    assert put.status_code == 200

    listed = client.get("/v1/admin/group-budgets", headers=admin_headers)
    assert listed.status_code == 200
    data = listed.json()
    row = next(g for g in data["groups"] if g["group_name"] == "test-group")
    assert row["weekly_token_budget"] == 12345
    assert row["allowed_models"] == ["gpt-5-nano"]
    assert "gpt-5-nano" in data["catalog_models"]


def test_invites_unconfigured_returns_503_and_empty_list(client, admin_headers):
    resp = client.post("/v1/admin/invites", json={"email": "new@user.com"}, headers=admin_headers)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "INVITES_NOT_CONFIGURED"
    resp = client.get("/v1/admin/invites", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json() == {"rows": [], "configured": False}


def test_invite_rejects_bad_email(client, admin_headers):
    resp = client.post("/v1/admin/invites", json={"email": "not-an-email"}, headers=admin_headers)
    assert resp.status_code == 422
