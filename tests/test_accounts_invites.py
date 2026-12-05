"""Built-in invitations: an administrator invites an address, and the link
lets that person create an account while signups are closed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import db, instance, mail
from api.app import app
from api.routers.admin import people_invites

PASSWORD = "correct horse battery"
PUBLIC = "https://tracker.example.test"


@pytest.fixture
def sent(monkeypatch):
    """The instance knows its address; invitation mail is captured."""
    monkeypatch.setattr(instance, "PUBLIC_URL", PUBLIC)
    captured: list[tuple[str, str]] = []
    monkeypatch.setattr(mail, "configured", lambda: True)
    monkeypatch.setattr(mail, "send_invite", lambda to, link: captured.append((to, link)))
    return captured


def _browser() -> TestClient:
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def admin():
    """The first account, so the administrator, with its CSRF header."""
    browser = _browser()
    resp = browser.post(
        "/v1/auth/signup", json={"email": "owner@example.test", "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    csrf = browser.get("/v1/auth/session").json()["csrf_token"]
    browser.headers["X-CSRF-Token"] = csrf
    return browser


def _invite(admin, email: str) -> dict:
    resp = admin.post("/v1/admin/invites", json={"email": email})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _token(created: dict) -> str:
    return created["invite_url"].split("invite=", 1)[1]


def test_an_invite_is_a_link_on_the_instance_and_is_mailed(admin, sent):
    created = _invite(admin, "New@Example.test")
    assert created["invite_url"].startswith(f"{PUBLIC}/auth/sign-up?invite=")
    assert created["emailed"] is True
    assert sent == [("new@example.test", created["invite_url"])]
    stored = db.query_one("SELECT email, token_hash FROM invites")
    assert stored["email"] == "new@example.test"
    assert _token(created).encode() not in bytes(stored["token_hash"])
    listed = admin.get("/v1/admin/invites").json()
    assert listed["configured"] is True
    assert [r["email"] for r in listed["rows"]] == ["new@example.test"]


def test_an_invited_address_signs_up_while_signups_are_closed(admin, sent):
    token = _token(_invite(admin, "new@example.test"))
    body = {"email": "new@example.test", "password": PASSWORD, "invite": token}
    resp = _browser().post("/v1/auth/signup", json=body)
    assert resp.status_code == 200, resp.text
    # The invite was mailed to the address, so it is verified already.
    assert resp.json()["status"] == "signed_in"
    used = db.query_one("SELECT used_at, used_by FROM invites")
    assert used["used_at"] is not None and used["used_by"] is not None
    assert admin.get("/v1/admin/invites").json()["rows"] == []

    again = _browser().post("/v1/auth/signup", json=body | {"email": "other@example.test"})
    assert again.status_code == 403
    assert again.json()["detail"]["code"] == "INVITE_INVALID"


def test_an_invite_is_for_its_own_address(admin, sent):
    token = _token(_invite(admin, "new@example.test"))
    resp = _browser().post(
        "/v1/auth/signup",
        json={"email": "someone@example.test", "password": PASSWORD, "invite": token},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "INVITE_INVALID"
    assert db.query_one("SELECT used_at FROM invites")["used_at"] is None


def test_a_revoked_or_expired_invite_admits_nobody(admin, sent):
    revoked = _invite(admin, "a@example.test")
    assert admin.delete(f"/v1/admin/invites/{revoked['pk']}").status_code == 200
    expired = _invite(admin, "b@example.test")
    db.execute(
        "UPDATE invites SET expires_at = now() - interval '1 second' WHERE id = %s",
        (int(expired["pk"]),),
    )
    for created, email in ((revoked, "a@example.test"), (expired, "b@example.test")):
        resp = _browser().post(
            "/v1/auth/signup",
            json={"email": email, "password": PASSWORD, "invite": _token(created)},
        )
        assert resp.json()["detail"]["code"] == "INVITE_INVALID"
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1


def test_an_invite_is_not_spent_when_signups_are_open(admin, sent, monkeypatch):
    monkeypatch.setattr(mail, "send_email_verification", lambda to, link: None)
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('signups_enabled', 'true'::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )
    token = _token(_invite(admin, "new@example.test"))
    resp = _browser().post(
        "/v1/auth/signup",
        json={"email": "new@example.test", "password": PASSWORD, "invite": token},
    )
    assert resp.status_code == 200
    assert db.query_one("SELECT used_at FROM invites")["used_at"] is None


def test_without_a_public_url_or_authentik_no_invite_can_be_made(admin, monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "")
    resp = admin.post("/v1/admin/invites", json={"email": "new@example.test"})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "INVITES_NOT_CONFIGURED"


def test_authentik_is_used_only_when_fully_configured(admin, sent, monkeypatch):
    monkeypatch.setattr(people_invites, "AUTHENTIK_URL", "https://auth.example.test")
    monkeypatch.setattr(people_invites, "AUTHENTIK_INVITE_TOKEN", "t")
    # No flow named: built-in invites, not a guessed default flow.
    assert _invite(admin, "new@example.test")["invite_url"].startswith(PUBLIC)

    calls: list[dict] = []

    class FakeAuthentik:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, path, json):
            calls.append(json)
            return type("R", (), {"status_code": 201, "json": lambda self: {"pk": "abc"}})()

    monkeypatch.setattr(people_invites, "AUTHENTIK_INVITE_FLOW", "enroll")
    monkeypatch.setattr(people_invites, "AUTHENTIK_INVITE_FLOW_PK", "flow-uuid")
    monkeypatch.setattr(people_invites, "_authentik", FakeAuthentik)
    created = _invite(admin, "other@example.test")
    assert created["invite_url"] == "https://auth.example.test/if/flow/enroll/?itoken=abc"
    assert calls[0]["flow"] == "flow-uuid"
