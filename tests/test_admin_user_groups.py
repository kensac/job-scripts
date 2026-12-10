"""An administrator sets the groups stored for a person, which their
sessions and access tokens are authorised by."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api import admin_groups, db
from api.app import app
from tests.auth_support import auth_headers
from tests.client_support import client as client

PASSWORD = "correct horse battery"


def _signed_up(email: str) -> tuple[TestClient, dict]:
    browser = TestClient(app, base_url="https://testserver")
    resp = browser.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    csrf = {"X-CSRF-Token": browser.get("/v1/auth/session").json()["csrf_token"]}
    return browser, csrf


def _user_id(email: str) -> int:
    return db.query_one("SELECT id FROM users WHERE email = %s", (email,))["id"]


def _open_signups() -> None:
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('signups_enabled', 'true'::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )


def test_stored_groups_decide_what_a_session_may_do(client):
    owner, owner_csrf = _signed_up("owner@example.test")
    _open_signups()
    member, _ = _signed_up("member@example.test")
    assert member.get("/v1/auth/session").json()["user"]["is_admin"] is False

    resp = owner.put(
        f"/v1/admin/users/{_user_id('member@example.test')}/groups",
        json={"groups": [admin_groups.GRANTED_ADMIN_GROUP, " staff ", "staff"]},
        headers=owner_csrf,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "groups": sorted([admin_groups.GRANTED_ADMIN_GROUP, "staff"]),
        "overwritten_by": [],
    }
    me = member.get("/v1/auth/session").json()["user"]
    assert me["is_admin"] is True


def test_the_last_administrator_cannot_be_demoted(client):
    owner, owner_csrf = _signed_up("owner@example.test")
    resp = owner.put(
        f"/v1/admin/users/{_user_id('owner@example.test')}/groups",
        json={"groups": ["staff"]},
        headers=owner_csrf,
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "LAST_ADMIN"
    assert owner.get("/v1/auth/session").json()["user"]["is_admin"] is True


def test_only_an_administrator_sets_groups(client):
    _signed_up("owner@example.test")
    _open_signups()
    member, member_csrf = _signed_up("member@example.test")
    resp = member.put(
        f"/v1/admin/users/{_user_id('member@example.test')}/groups",
        json={"groups": [admin_groups.GRANTED_ADMIN_GROUP]},
        headers=member_csrf,
    )
    assert resp.status_code == 403


def test_an_unknown_person_is_404(client):
    owner, owner_csrf = _signed_up("owner@example.test")
    resp = owner.put("/v1/admin/users/999999/groups", json={"groups": []}, headers=owner_csrf)
    assert resp.status_code == 404


def _follow_identity_provider() -> None:
    db.execute(
        "INSERT INTO app_config (key, value) "
        "VALUES ('groups_follow_identity_provider', 'true'::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )


def test_the_proxy_header_gives_a_new_account_its_groups(client):
    _signed_up("owner@example.test")
    proxied = auth_headers("proxied-sub", "proxied@example.test", ["internal-testers", "staff"])
    me = client.get("/v1/auth/session", headers=proxied).json()["user"]
    assert sorted(me["groups"]) == ["internal-testers", "staff"]


def test_the_proxy_header_leaves_an_administrators_edit(client):
    owner, owner_csrf = _signed_up("owner@example.test")
    proxied = auth_headers("proxied-sub", "proxied@example.test", ["internal-testers"])
    assert client.get("/v1/auth/session", headers=proxied).status_code == 200
    resp = owner.put(
        f"/v1/admin/users/{_user_id('proxied@example.test')}/groups",
        json={"groups": ["family"]},
        headers=owner_csrf,
    )
    assert resp.json() == {"groups": ["family"], "overwritten_by": []}
    me = client.get("/v1/auth/session", headers=proxied).json()["user"]
    assert me["groups"] == ["family"]
    # Nor does the header make anyone an administrator after creation.
    promoted = auth_headers(
        "proxied-sub", "proxied@example.test", [admin_groups.GRANTED_ADMIN_GROUP]
    )
    assert client.get("/v1/auth/session", headers=promoted).json()["user"]["is_admin"] is False


def test_with_groups_following_the_proxy_its_header_replaces_them(client):
    """The proxy is the deployment's own and holds the service token, so with
    groups following it, its admin groups are trusted as sent."""
    _signed_up("owner@example.test")
    _follow_identity_provider()
    proxied = auth_headers("proxied-sub", "proxied@example.test", ["internal-testers"])
    assert client.get("/v1/auth/session", headers=proxied).status_code == 200
    promoted = auth_headers(
        "proxied-sub", "proxied@example.test", [admin_groups.GRANTED_ADMIN_GROUP]
    )
    me = client.get("/v1/auth/session", headers=promoted).json()["user"]
    assert me["groups"] == [admin_groups.GRANTED_ADMIN_GROUP] and me["is_admin"] is True


def test_the_answer_says_the_proxy_will_replace_a_proxied_persons_groups(client):
    owner, owner_csrf = _signed_up("owner@example.test")
    _follow_identity_provider()
    proxied = auth_headers("proxied-sub", "proxied@example.test", ["internal-testers"])
    assert client.get("/v1/auth/session", headers=proxied).status_code == 200
    resp = owner.put(
        f"/v1/admin/users/{_user_id('proxied@example.test')}/groups",
        json={"groups": []},
        headers=owner_csrf,
    )
    assert resp.status_code == 200
    assert resp.json() == {"groups": [], "overwritten_by": ["proxy"]}
