"""A session cookie authenticates a person as the proxy does, and a write it
authenticates must come from the instance or carry the session's token."""

from __future__ import annotations

import hashlib

import pytest

from api import db, instance
from api.accounts import passwords, sessions
from tests.auth_support import auth_headers
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.users import make_user

ORIGIN = "https://tracker.example.test"


@pytest.fixture
def public_url(monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", ORIGIN)


def _signed_in(client, groups: list[str] | None = None) -> tuple[int, str]:
    user_id = make_user(sub="session-person", email="person@example.test", groups=groups)
    issued = sessions.issue(user_id, user_agent="pytest", address="127.0.0.1")
    client.cookies.set(sessions.COOKIE, issued.token)
    return user_id, issued.token


def test_a_session_resolves_to_its_person_with_stored_groups(client):
    user_id, token = _signed_in(client, groups=["jobtracker-admins"])
    resp = client.get("/v1/auth/session")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["id"] == user_id
    assert body["user"]["groups"] == ["jobtracker-admins"]
    assert body["user"]["is_admin"] is True
    assert body["csrf_token"] == sessions.csrf_token(token)
    assert body["expires_at"] is not None
    # An admin route accepts the same session.
    assert client.get("/v1/admin/group-budgets").status_code == 200


def test_the_table_holds_only_the_tokens_hash(client):
    _, token = _signed_in(client)
    stored = db.query("SELECT token_hash FROM user_sessions")
    assert [bytes(r["token_hash"]) for r in stored] == [hashlib.sha256(token.encode()).digest()]


def test_no_cookie_and_no_service_token_is_unauthenticated(client):
    resp = client.get("/v1/auth/session")
    assert resp.status_code == 401


def test_an_unknown_expired_or_revoked_session_is_refused(client):
    client.cookies.set(sessions.COOKIE, "not-a-session")
    assert client.get("/v1/auth/session").status_code == 401

    _, token = _signed_in(client)
    db.execute("UPDATE user_sessions SET expires_at = now() - interval '1 second'")
    assert client.get("/v1/auth/session").status_code == 401

    _, token = _signed_in(client)
    sessions.revoke(token)
    assert client.get("/v1/auth/session").status_code == 401


def test_a_password_replaced_while_it_was_checked_signs_nobody_in(client, monkeypatch):
    user_id = make_user(sub="password-person", email="person@example.test")
    row = db.query_one(
        "INSERT INTO user_identities (user_id, kind, issuer, subject, password_hash) "
        "VALUES (%s, 'password', '', 'person@example.test', %s) RETURNING id",
        (user_id, passwords.hash_password("the old password")),
    )
    assert row is not None
    replacement = passwords.hash_password("the new password")
    verify = passwords.verify

    def replaced_meanwhile(stored_hash: str | None, password: str) -> bool:
        ok = verify(stored_hash, password)
        passwords.replace(row["id"], replacement, keep_session_id=None, reset=True)
        return ok

    monkeypatch.setattr(passwords, "verify", replaced_meanwhile)
    resp = client.post(
        "/v1/auth/login", json={"email": "person@example.test", "password": "the old password"}
    )
    assert resp.status_code == 401
    assert db.query("SELECT id FROM user_sessions") == []


def test_a_write_without_origin_or_token_is_refused(client, public_url):
    _signed_in(client)
    resp = client.post("/v1/users/bootstrap")
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "CSRF_REFUSED"
    foreign = client.post("/v1/users/bootstrap", headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    wrong = client.post("/v1/users/bootstrap", headers={"X-CSRF-Token": "0" * 64})
    assert wrong.status_code == 403


def test_a_write_from_the_instance_origin_is_accepted(client, public_url):
    _signed_in(client)
    resp = client.post("/v1/users/bootstrap", headers={"Origin": ORIGIN})
    assert resp.status_code == 200, resp.text


def test_a_write_carrying_the_csrf_token_is_accepted_from_any_origin(client):
    # No public URL: the extension's own origin can only pass with the token.
    _, token = _signed_in(client)
    resp = client.post(
        "/v1/users/bootstrap",
        headers={"Origin": "chrome-extension://abc", "X-CSRF-Token": sessions.csrf_token(token)},
    )
    assert resp.status_code == 200, resp.text


def test_logout_revokes_the_session_and_clears_the_cookie(client, public_url):
    _signed_in(client)
    resp = client.post("/v1/auth/logout", headers={"Origin": ORIGIN})
    assert resp.status_code == 200
    assert (
        'jt_session=""' in resp.headers["set-cookie"] or "Max-Age=0" in resp.headers["set-cookie"]
    )
    assert db.query_one("SELECT revoked_at FROM user_sessions")["revoked_at"] is not None
    assert client.get("/v1/auth/session").status_code == 401


def test_logout_from_another_site_is_refused(client, public_url):
    _signed_in(client)
    resp = client.post("/v1/auth/logout", headers={"Origin": "https://evil.example"})
    assert resp.status_code == 403
    assert db.query_one("SELECT revoked_at FROM user_sessions")["revoked_at"] is None


def test_a_proxied_person_gets_a_proxy_identity(client):
    headers = auth_headers("proxied-person", "p@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=headers).status_code == 200
    rows = db.query("SELECT kind, issuer, subject FROM user_identities")
    assert rows == [{"kind": "proxy", "issuer": "", "subject": "proxied-person"}]
    # The proxied view of the session route has no session of this API's.
    body = client.get("/v1/auth/session", headers=headers).json()
    assert body["csrf_token"] is None


def test_a_row_without_its_proxy_identity_gains_it_on_the_next_request(client):
    # A row an older image provisioned during a roll, after the backfill ran.
    user_id = make_user(sub="older-image-person")
    headers = auth_headers("older-image-person", "o@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=headers).status_code == 200
    row = db.query_one("SELECT user_id FROM user_identities WHERE subject = 'older-image-person'")
    assert row == {"user_id": user_id}


def test_closed_signups_admit_the_configured_internal_groups(client, admin_headers):
    client.put("/v1/admin/config/signups_enabled", json={"value": False}, headers=admin_headers)
    internal = auth_headers("internal-person", "i@example.test", ["internal-testers"])
    assert client.post("/v1/users/bootstrap", headers=internal).status_code == 200
    outsider = auth_headers("outside-person", "x@example.test", ["members"])
    assert client.post("/v1/users/bootstrap", headers=outsider).status_code == 403


def test_a_non_ascii_csrf_header_is_refused_not_an_error(client, public_url):
    _signed_in(client)
    resp = client.post("/v1/users/bootstrap", headers={"X-CSRF-Token": b"\xe9"})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("https://Jobs.Example.com:443/", "https://jobs.example.com"),
        ("http://localhost:3000", "http://localhost:3000"),
        ("https://user:pw@jobs.example.com/tracker", "https://jobs.example.com"),
        ("https://bücher.example", "https://xn--bcher-kva.example"),
        ("jobs.example.com", None),
        ("", None),
    ],
)
def test_the_public_origin_is_spelled_as_a_browser_sends_it(monkeypatch, url, origin):
    monkeypatch.setattr(instance, "PUBLIC_URL", url)
    assert instance.public_origin() == origin


def test_a_public_url_with_a_path_is_matched_by_its_origin_alone(client, monkeypatch):
    # An instance served under a path, as one behind a site's subdirectory is:
    # a browser's Origin never carries the path, so the check compares
    # scheme, host and port only.
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://www.example.test/job-tracker")
    _signed_in(client)
    ok = client.post("/v1/users/bootstrap", headers={"Origin": "https://www.example.test"})
    assert ok.status_code == 200, ok.text
    for origin in ("https://www.example.test/job-tracker", "https://example.test"):
        refused = client.post("/v1/users/bootstrap", headers={"Origin": origin})
        assert refused.status_code == 403
