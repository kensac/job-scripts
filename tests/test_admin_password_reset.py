"""An administrator resets a password without mail: from the command line in
the container, and through the admin users API."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from api import db
from api.accounts import access_tokens, reset_password
from api.app import app
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers

PASSWORD = "correct horse battery"


def _browser() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def _signup(client: TestClient, email: str) -> int:
    resp = client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()["session"]["user"]["id"]


def _login(client: TestClient, email: str, password: str) -> int:
    return client.post("/v1/auth/login", json={"email": email, "password": password}).status_code


def _set(key: str, value) -> None:
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (%s, %s::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, json.dumps(value)),
    )


def _open_signups() -> None:
    _set("signups_enabled", True)


def _lock_out(email: str) -> None:
    """Fail sign-in as often as the per-account limit allows, then check
    that the right password is refused too."""
    _set("login_failures_per_account_hourly", 2)
    for _ in range(2):
        assert _login(_browser(), email, "wrong guess") == 401
    assert _login(_browser(), email, PASSWORD) == 429


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.get("/v1/auth/session").json()["csrf_token"]}


def test_without_mail_the_reset_refusal_names_the_command():
    resp = _browser().post("/v1/auth/password-reset", json={"email": "owner@example.test"})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "MAIL_NOT_CONFIGURED"
    assert reset_password.COMMAND in resp.json()["detail"]["message"]


def test_the_command_resets_a_password_without_mail_and_ends_every_session(capsys):
    owner = _browser()
    user_id = _signup(owner, "owner@example.test")
    _, token = access_tokens.mint(user_id, "laptop")

    assert reset_password.main(["  Owner@Example.test "]) == 0
    printed = capsys.readouterr().out
    new = printed.split("shown once:", 1)[1].split()[0]

    assert owner.get("/v1/auth/session").status_code == 401
    assert access_tokens.resolve(token) is None
    assert _login(_browser(), "owner@example.test", PASSWORD) == 401
    assert _login(_browser(), "owner@example.test", new) == 200


def test_the_command_refuses_an_address_without_a_password_account(capsys):
    _signup(_browser(), "owner@example.test")
    assert reset_password.main(["ghost@example.test"]) == 1
    assert "ghost@example.test" in capsys.readouterr().err
    assert _login(_browser(), "owner@example.test", PASSWORD) == 200


def test_an_administrator_resets_another_persons_password_and_ends_their_sessions():
    admin = _browser()
    _signup(admin, "owner@example.test")
    _open_signups()
    person = _browser()
    person_id = _signup(person, "person@example.test")

    resp = admin.post(f"/v1/admin/users/{person_id}/password", headers=_csrf(admin))
    assert resp.status_code == 200, resp.text
    assert resp.headers["cache-control"] == "no-store"
    new = resp.json()["password"]

    assert person.get("/v1/auth/session").status_code == 401
    assert admin.get("/v1/auth/session").status_code == 200
    assert _login(_browser(), "person@example.test", PASSWORD) == 401
    assert _login(_browser(), "person@example.test", new) == 200


def test_an_administrator_resetting_their_own_password_keeps_this_session():
    admin = _browser()
    admin_id = _signup(admin, "owner@example.test")
    elsewhere = _browser()
    assert _login(elsewhere, "owner@example.test", PASSWORD) == 200

    resp = admin.post(f"/v1/admin/users/{admin_id}/password", headers=_csrf(admin))
    assert resp.status_code == 200, resp.text
    assert admin.get("/v1/auth/session").status_code == 200
    assert elsewhere.get("/v1/auth/session").status_code == 401


def test_a_person_who_is_not_an_administrator_cannot_reset_a_password():
    admin = _browser()
    admin_id = _signup(admin, "owner@example.test")
    _open_signups()
    person = _browser()
    _signup(person, "person@example.test")

    resp = person.post(f"/v1/admin/users/{admin_id}/password", headers=_csrf(person))
    assert resp.status_code == 403
    assert admin.get("/v1/auth/session").status_code == 200
    assert _login(_browser(), "owner@example.test", PASSWORD) == 200


@pytest.mark.parametrize(
    ("who", "status", "code"), [("proxied", 409, "NO_PASSWORD"), ("nobody", 404, "NOT_FOUND")]
)
def test_a_reset_needs_a_password_account(client, admin_headers, user_headers, who, status, code):
    if who == "proxied":
        row = db.query_one("SELECT id FROM users WHERE sub = 'test-user'")
        assert row is not None
        target = row["id"]
    else:
        target = 999_999_999
    resp = client.post(f"/v1/admin/users/{target}/password", headers=admin_headers)
    assert resp.status_code == status
    assert resp.json()["detail"]["code"] == code


def test_the_command_lifts_the_lock_failed_sign_ins_put_on_the_account(capsys):
    _signup(_browser(), "owner@example.test")
    _lock_out("owner@example.test")

    assert reset_password.main(["owner@example.test"]) == 0
    new = capsys.readouterr().out.split("shown once:", 1)[1].split()[0]
    assert _login(_browser(), "owner@example.test", new) == 200


def test_the_admin_route_lifts_the_lock_failed_sign_ins_put_on_the_account():
    admin = _browser()
    _signup(admin, "owner@example.test")
    _open_signups()
    person_id = _signup(_browser(), "person@example.test")
    _lock_out("person@example.test")

    resp = admin.post(f"/v1/admin/users/{person_id}/password", headers=_csrf(admin))
    assert resp.status_code == 200, resp.text
    assert _login(_browser(), "person@example.test", resp.json()["password"]) == 200
