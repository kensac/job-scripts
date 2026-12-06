"""Personal access tokens: minted from a signed-in browser, shown once, sent
as a bearer token, listed and revoked, and never administering."""

from __future__ import annotations

import hashlib

from api import db
from api.accounts import passwords, sessions
from tests.auth_support import auth_headers


def _browser(client, f, groups: list[str]) -> dict[str, str]:
    """A signed-in browser's cookie, and the CSRF header its writes carry."""
    user_id = f.make_user(sub="token-person", email="t@example.test", groups=groups)
    issued = sessions.issue(user_id, user_agent=None, address=None)
    client.cookies.set(sessions.COOKIE, issued.token)
    return {"X-CSRF-Token": sessions.csrf_token(issued.token)}


def _mint(client, csrf, name="Laptop extension") -> dict:
    resp = client.post("/v1/auth/tokens", json={"name": name}, headers=csrf)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_a_minted_token_authenticates_its_person_without_csrf(client, f):
    csrf = _browser(client, f, [])
    minted = _mint(client, csrf)
    assert minted["token"].startswith("jt_")
    stored = db.query_one("SELECT token_hash FROM access_tokens")
    assert bytes(stored["token_hash"]) == hashlib.sha256(minted["token"].encode()).digest()

    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {minted['token']}", "Origin": "chrome-extension://x"}
    me = client.get("/v1/auth/session", headers=bearer).json()
    assert me["user"]["email"] == "t@example.test"
    assert client.post("/v1/users/bootstrap", headers=bearer).status_code == 200
    assert db.query_one("SELECT last_used_at FROM access_tokens")["last_used_at"] is not None


def test_the_list_shows_names_and_last_use_but_never_the_token(client, f):
    csrf = _browser(client, f, [])
    first = _mint(client, csrf, "one")
    second = _mint(client, csrf, "two")
    page = client.get("/v1/auth/tokens", params={"first": 1}).json()
    assert page["total_count"] == 2
    assert [n["name"] for n in page["nodes"]] == ["two"]
    assert "token" not in page["nodes"][0]
    rest = client.get(
        "/v1/auth/tokens", params={"first": 1, "after": page["page_info"]["end_cursor"]}
    ).json()
    assert [n["id"] for n in rest["nodes"]] == [first["id"]]
    assert rest["page_info"]["has_next_page"] is False
    assert second["id"] != first["id"]


def test_a_revoked_token_stops_working(client, f):
    csrf = _browser(client, f, [])
    minted = _mint(client, csrf)
    assert client.delete(f"/v1/auth/tokens/{minted['id']}", headers=csrf).status_code == 200
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {minted['token']}"}
    assert client.get("/v1/auth/session", headers=bearer).status_code == 401
    assert client.get("/v1/auth/tokens", params={"first": 5}).status_code == 401


def test_a_token_cannot_administer_or_mint_another(client, f):
    csrf = _browser(client, f, ["jobtracker-admins"])
    minted = _mint(client, csrf)
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {minted['token']}"}
    admin = client.get("/v1/admin/group-budgets", headers=bearer)
    assert admin.status_code == 403
    assert admin.json()["detail"]["code"] == "TOKEN_NOT_ALLOWED"
    assert client.get("/v1/auth/session", headers=bearer).json()["user"]["is_admin"] is False
    again = client.post("/v1/auth/tokens", json={"name": "x"}, headers=bearer)
    assert again.status_code == 403


def test_a_person_cannot_revoke_someone_elses_token(client, f):
    csrf = _browser(client, f, [])
    minted = _mint(client, csrf)
    client.cookies.clear()
    other = auth_headers("other-person", "o@example.test", ["internal-testers"])
    assert client.delete(f"/v1/auth/tokens/{minted['id']}", headers=other).status_code == 404
    assert db.query_one("SELECT revoked_at FROM access_tokens")["revoked_at"] is None


def test_an_unknown_bearer_token_is_refused(client):
    for token in ("jt_nothing", "not-even-prefixed"):
        resp = client.get("/v1/auth/session", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


def test_a_password_change_revokes_every_token_and_a_token_cannot_make_one(client, f):
    csrf = _browser(client, f, [])
    user_id = db.query_one("SELECT id FROM users")["id"]
    db.execute(
        "INSERT INTO user_identities (user_id, kind, subject, password_hash) "
        "VALUES (%s, 'password', 't@example.test', %s)",
        (user_id, passwords.hash_password("the old password")),
    )
    minted = _mint(client, csrf)
    bearer = {"Authorization": f"Bearer {minted['token']}"}
    body = {"current_password": "the old password", "new_password": "the new password"}
    by_token = client.post("/v1/auth/password", json=body, headers=bearer)
    assert by_token.status_code == 403
    assert client.post("/v1/auth/password", json=body, headers=csrf).status_code == 200
    client.cookies.clear()
    assert client.get("/v1/auth/session", headers=bearer).status_code == 401


def test_a_token_cannot_remove_a_way_of_signing_in(client, f):
    csrf = _browser(client, f, [])
    user_id = db.query_one("SELECT id FROM users")["id"]
    db.execute(
        "INSERT INTO user_identities (user_id, kind, subject, password_hash) "
        "VALUES (%s, 'password', 't@example.test', %s)",
        (user_id, passwords.hash_password("the password")),
    )
    provider = db.query_one(
        "INSERT INTO user_identities (user_id, kind, issuer, subject) "
        "VALUES (%s, 'oidc', 'https://idp.example.test', 'person') RETURNING id",
        (user_id,),
    )
    minted = _mint(client, csrf)
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {minted['token']}"}
    resp = client.delete(f"/v1/auth/identities/{provider['id']}", headers=bearer)
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "TOKEN_NOT_ALLOWED"
    left = db.query_one("SELECT count(*) AS n FROM user_identities WHERE user_id = %s", (user_id,))
    assert left["n"] == 2
