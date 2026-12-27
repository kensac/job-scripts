"""Email and password accounts, the first-run administrator, and the limits
on guessing."""

from __future__ import annotations

import json
import smtplib
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from api import db, identity, instance, outbound_mail
from api.accounts import access_tokens, mail_links, passwords
from api.accounts import users as accounts
from api.app import app
from tests.auth_support import auth_headers
from tests.client_support import client as client

PASSWORD = "correct horse battery"


@pytest.fixture
def web():
    """A browser on the instance: https, so the Secure cookie is sent back."""
    return TestClient(app, base_url="https://testserver")


def _set(key: str, value) -> None:
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (%s, %s::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, json.dumps(value)),
    )


def _signup(client, email: str, password: str = PASSWORD):
    return client.post("/v1/auth/signup", json={"email": email, "password": password})


@pytest.fixture
def mailbox(monkeypatch):
    """Mail that can be sent, captured instead of relayed."""
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mail_links, "available", lambda: True)
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://tracker.example.test")
    for kind in ("email_verification", "password_reset", "signup_attempt_notice"):
        monkeypatch.setattr(
            outbound_mail, f"send_{kind}", lambda to, link, kind=kind: sent.append((kind, to, link))
        )
    return sent


def _token(link: str) -> str:
    return link.split("token=", 1)[1]


def test_the_first_account_on_an_empty_instance_is_the_administrator(web):
    resp = _signup(web, "Owner@Example.test")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "signed_in"
    assert body["session"]["user"]["is_admin"] is True
    assert body["session"]["user"]["groups"] == [identity.GRANTED_ADMIN_GROUP]
    me = web.get("/v1/auth/session").json()
    assert me["user"]["email"] == "owner@example.test"
    assert me["user"]["is_admin"] is True


def test_signups_are_invite_only_after_the_first_account(web):
    assert _signup(web, "owner@example.test").status_code == 200
    closed = _signup(TestClient(app, base_url="https://testserver"), "second@example.test")
    assert closed.status_code == 403
    assert closed.json()["detail"]["code"] == "SIGNUPS_DISABLED"

    _set("signups_enabled", True)
    second = _signup(TestClient(app, base_url="https://testserver"), "second@example.test")
    assert second.status_code == 200
    assert second.json()["session"]["user"]["is_admin"] is False


def test_two_first_signups_at_once_make_one_administrator():
    def create(n: int) -> accounts.Created:
        email = f"racer{n}@example.test"
        return accounts.create(
            email=email,
            name="",
            groups=[],
            identity=accounts.NewIdentity(
                kind="password", subject=email, password_hash=passwords.hash_password(PASSWORD)
            ),
            admitted=True,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        created = list(pool.map(create, range(8)))
    assert sum(c.first for c in created) == 1
    admins = db.query(
        "SELECT id FROM users WHERE %s = ANY(groups)", (identity.GRANTED_ADMIN_GROUP,)
    )
    assert len(admins) == 1


def test_a_taken_email_is_refused_when_no_mail_can_hide_it(web):
    assert _signup(web, "owner@example.test").status_code == 200
    _set("signups_enabled", True)
    again = _signup(TestClient(app, base_url="https://testserver"), "OWNER@example.test")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "EMAIL_TAKEN"


def test_a_wrong_password_and_an_unknown_email_answer_alike(web):
    _signup(web, "owner@example.test")
    wrong = web.post("/v1/auth/login", json={"email": "owner@example.test", "password": "nope"})
    unknown = web.post("/v1/auth/login", json={"email": "ghost@example.test", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_login_reads_the_email_as_signup_stored_it(web):
    _signup(web, "owner@example.test")
    fresh = TestClient(app, base_url="https://testserver")
    resp = fresh.post(
        "/v1/auth/login", json={"email": " Owner@example.test ", "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    assert fresh.get("/v1/auth/session").json()["user"]["email"] == "owner@example.test"


def _password_identity() -> dict:
    row = db.query_one(
        "SELECT password_hash, last_used_at FROM user_identities "
        "WHERE kind = 'password' AND subject = 'owner@example.test'"
    )
    assert row is not None
    return row


def _sign_in() -> None:
    fresh = TestClient(app, base_url="https://testserver")
    resp = fresh.post("/v1/auth/login", json={"email": "owner@example.test", "password": PASSWORD})
    assert resp.status_code == 200, resp.text


def test_a_sign_in_rehashes_a_password_stored_at_older_parameters(web):
    _signup(web, "owner@example.test")
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    db.execute(
        "UPDATE user_identities SET password_hash = %s, last_used_at = NULL "
        "WHERE kind = 'password' AND subject = 'owner@example.test'",
        (weak,),
    )
    _sign_in()
    after = _password_identity()
    assert after["last_used_at"] is not None
    assert after["password_hash"] != weak
    assert not PasswordHasher().check_needs_rehash(after["password_hash"])
    assert passwords.verify(after["password_hash"], PASSWORD)


def test_a_sign_in_keeps_a_password_stored_at_current_parameters(web):
    _signup(web, "owner@example.test")
    before = _password_identity()
    _sign_in()
    after = _password_identity()
    assert after["password_hash"] == before["password_hash"]
    assert after["last_used_at"] is not None


def test_repeated_failures_lock_the_account_for_the_hour(web):
    _signup(web, "owner@example.test")
    _set("login_failures_per_account_hourly", 2)
    for _ in range(2):
        assert (
            web.post(
                "/v1/auth/login", json={"email": "owner@example.test", "password": "nope"}
            ).status_code
            == 401
        )
    locked = web.post("/v1/auth/login", json={"email": "owner@example.test", "password": PASSWORD})
    assert locked.status_code == 429
    # The limit is per email whether or not it has an account, so it says nothing.
    other = web.post("/v1/auth/login", json={"email": "ghost@example.test", "password": "nope"})
    assert other.status_code == 401


def test_one_address_is_limited_across_accounts(web):
    _set("auth_attempts_per_address_hourly", 3)
    for n in range(3):
        web.post("/v1/auth/login", json={"email": f"g{n}@example.test", "password": "nope"})
    assert (
        web.post(
            "/v1/auth/login", json={"email": "g9@example.test", "password": "nope"}
        ).status_code
        == 429
    )


def test_changing_the_password_ends_every_other_session(web):
    _signup(web, "owner@example.test")
    other = TestClient(app, base_url="https://testserver")
    other.post("/v1/auth/login", json={"email": "owner@example.test", "password": PASSWORD})
    token = web.get("/v1/auth/session").json()["csrf_token"]
    wrong = web.post(
        "/v1/auth/password",
        json={"current_password": "nope", "new_password": "another long one"},
        headers={"X-CSRF-Token": token},
    )
    assert wrong.status_code == 401
    changed = web.post(
        "/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "another long one"},
        headers={"X-CSRF-Token": token},
    )
    assert changed.status_code == 200, changed.text
    assert web.get("/v1/auth/session").status_code == 200
    assert other.get("/v1/auth/session").status_code == 401
    assert (
        other.post(
            "/v1/auth/login", json={"email": "owner@example.test", "password": "another long one"}
        ).status_code
        == 200
    )


def test_a_short_password_is_refused(web):
    assert _signup(web, "owner@example.test", "short").status_code == 422


def test_sign_in_from_another_site_is_refused(web, monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://tracker.example.test")
    resp = web.post(
        "/v1/auth/signup",
        json={"email": "owner@example.test", "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403
    assert db.query("SELECT id FROM users") == []


def test_with_mail_a_new_account_waits_for_its_address(web, mailbox):
    _signup(web, "owner@example.test")  # the first account is signed straight in
    _set("signups_enabled", True)
    second = TestClient(app, base_url="https://testserver")
    resp = _signup(second, "second@example.test")
    assert resp.json() == {"status": "verify_email", "session": None}
    kind, to, link = mailbox[-1]
    assert (kind, to) == ("email_verification", "second@example.test")
    assert link.startswith("https://tracker.example.test/auth/verify-email?token=")

    early = second.post(
        "/v1/auth/login", json={"email": "second@example.test", "password": PASSWORD}
    )
    assert early.status_code == 403
    assert early.json()["detail"]["code"] == "EMAIL_UNVERIFIED"

    verified = second.post("/v1/auth/verify-email", json={"token": _token(link)})
    assert verified.status_code == 200, verified.text
    assert second.get("/v1/auth/session").json()["user"]["email"] == "second@example.test"
    reused = second.post("/v1/auth/verify-email", json={"token": _token(link)})
    assert reused.status_code == 400


def test_with_mail_a_taken_email_answers_as_a_new_one_and_mails_the_owner(web, mailbox):
    _signup(web, "owner@example.test")
    _set("signups_enabled", True)
    resp = _signup(TestClient(app, base_url="https://testserver"), "owner@example.test", "x" * 12)
    assert resp.json() == {"status": "verify_email", "session": None}
    assert mailbox[-1][:2] == ("signup_attempt_notice", "owner@example.test")


def test_a_reset_link_sets_the_password_once_and_ends_every_session(web, mailbox):
    _signup(web, "owner@example.test")
    asked = web.post("/v1/auth/password-reset", json={"email": "owner@example.test"})
    assert asked.status_code == 202
    nobody = web.post("/v1/auth/password-reset", json={"email": "ghost@example.test"})
    assert nobody.status_code == 202
    resets = [m for m in mailbox if m[0] == "password_reset"]
    assert [m[1] for m in resets] == ["owner@example.test"]

    token = _token(resets[0][2])
    done = web.post(
        "/v1/auth/password-reset/confirm", json={"token": token, "new_password": "brand new pass"}
    )
    assert done.status_code == 200
    assert web.get("/v1/auth/session").status_code == 401
    again = web.post(
        "/v1/auth/password-reset/confirm", json={"token": token, "new_password": "brand new pass"}
    )
    assert again.status_code == 400
    assert (
        web.post(
            "/v1/auth/login", json={"email": "owner@example.test", "password": "brand new pass"}
        ).status_code
        == 200
    )


def test_a_replaced_password_ends_every_link_mailed_before_it(web, mailbox):
    _signup(web, "owner@example.test")
    _set("signups_enabled", True)
    second = TestClient(app, base_url="https://testserver")
    _signup(second, "second@example.test")
    for _ in range(2):
        second.post("/v1/auth/password-reset", json={"email": "second@example.test"})
    verify = _token(next(m for m in mailbox if m[0] == "email_verification")[2])
    followed, unused = (_token(m[2]) for m in mailbox if m[0] == "password_reset")

    def confirm(token: str) -> int:
        return second.post(
            "/v1/auth/password-reset/confirm",
            json={"token": token, "new_password": "brand new pass"},
        ).status_code

    assert confirm(followed) == 200
    assert confirm(unused) == 400
    assert second.post("/v1/auth/verify-email", json={"token": verify}).status_code == 400


def test_a_followed_reset_link_lifts_the_lock_and_asking_for_one_does_not(web, mailbox):
    _signup(web, "owner@example.test")
    _set("login_failures_per_account_hourly", 2)
    for _ in range(2):
        web.post("/v1/auth/login", json={"email": "owner@example.test", "password": "nope"})
    assert (
        web.post("/v1/auth/password-reset", json={"email": "owner@example.test"}).status_code == 202
    )
    still = web.post("/v1/auth/login", json={"email": "owner@example.test", "password": PASSWORD})
    assert still.status_code == 429

    token = _token(next(m for m in mailbox if m[0] == "password_reset")[2])
    done = web.post(
        "/v1/auth/password-reset/confirm", json={"token": token, "new_password": "brand new pass"}
    )
    assert done.status_code == 200
    again = web.post(
        "/v1/auth/login", json={"email": "owner@example.test", "password": "brand new pass"}
    )
    assert again.status_code == 200, again.text


def test_a_reset_request_answers_alike_when_the_relay_fails(web, mailbox, monkeypatch):
    _signup(web, "owner@example.test")

    def refused(to: str, link: str) -> None:
        raise smtplib.SMTPRecipientsRefused({to: (550, b"no")})

    monkeypatch.setattr(outbound_mail, "send_password_reset", refused)
    for email in ("owner@example.test", "ghost@example.test"):
        resp = web.post("/v1/auth/password-reset", json={"email": email})
        assert resp.status_code == 202, resp.text


def test_a_reset_that_fails_partway_changes_nothing_and_keeps_its_link(web, mailbox, monkeypatch):
    _signup(web, "owner@example.test")
    web.post("/v1/auth/password-reset", json={"email": "owner@example.test"})
    token = _token(next(m for m in mailbox if m[0] == "password_reset")[2])
    revoke_all = access_tokens.revoke_all

    def broken(user_id: int) -> None:
        raise RuntimeError("revoking the tokens failed")

    monkeypatch.setattr(access_tokens, "revoke_all", broken)
    body = {"token": token, "new_password": "brand new pass"}
    with pytest.raises(RuntimeError):
        web.post("/v1/auth/password-reset/confirm", json=body)
    assert web.get("/v1/auth/session").status_code == 200
    old = {"email": "owner@example.test", "password": PASSWORD}
    assert (
        TestClient(app, base_url="https://testserver").post("/v1/auth/login", json=old).status_code
        == 200
    )

    monkeypatch.setattr(access_tokens, "revoke_all", revoke_all)
    assert web.post("/v1/auth/password-reset/confirm", json=body).status_code == 200
    assert web.get("/v1/auth/session").status_code == 401


def test_without_mail_reset_says_it_cannot(web):
    resp = web.post("/v1/auth/password-reset", json={"email": "owner@example.test"})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "MAIL_NOT_CONFIGURED"


def test_providers_describe_what_this_instance_can_do(web):
    first = web.get("/v1/auth/providers").json()
    assert first == {
        "first_run": True,
        "password": {
            "enabled": True,
            "signup_open": False,
            "email_verification": False,
            "password_reset": False,
        },
        "providers": [],
        "auto_redirect": None,
    }
    _signup(web, "owner@example.test")
    assert web.get("/v1/auth/providers").json()["first_run"] is False


def test_the_environment_seeds_the_first_administrator_once(monkeypatch):
    monkeypatch.setenv("JOBTRACKER_ADMIN_EMAIL", "Seed@Example.test")
    monkeypatch.setenv("JOBTRACKER_ADMIN_PASSWORD", "seeded password")
    accounts.seed_admin_from_env()
    accounts.seed_admin_from_env()
    rows = db.query(
        "SELECT u.email, u.groups, i.password_hash, i.email_verified_at "
        "FROM users u JOIN user_identities i ON i.user_id = u.id"
    )
    assert len(rows) == 1
    assert rows[0]["email"] == "seed@example.test"
    assert rows[0]["groups"] == [identity.GRANTED_ADMIN_GROUP]
    assert passwords.verify(rows[0]["password_hash"], "seeded password")
    assert rows[0]["email_verified_at"] is not None


def test_the_first_proxied_person_enters_a_closed_empty_instance(client):
    first = auth_headers("first-proxied", "f@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=first).status_code == 200
    second = auth_headers("second-proxied", "s@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=second).status_code == 403


def test_concurrent_guesses_cannot_outrun_the_account_limit(web):
    _signup(web, "owner@example.test")
    _set("login_failures_per_account_hourly", 3)

    def guess(n: int) -> int:
        browser = TestClient(app, base_url="https://testserver")
        return browser.post(
            "/v1/auth/login", json={"email": "owner@example.test", "password": f"guess {n}"}
        ).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        codes = list(pool.map(guess, range(12)))
    # Each guess is counted before its password is checked, so at most the
    # limit of them ever reach the check.
    assert codes.count(401) <= 3
    assert set(codes) <= {401, 429}


def test_wrong_current_passwords_count_toward_the_account_limit(web):
    _signup(web, "owner@example.test")
    _set("login_failures_per_account_hourly", 2)
    csrf = {"X-CSRF-Token": web.get("/v1/auth/session").json()["csrf_token"]}
    for _ in range(2):
        web.post(
            "/v1/auth/password",
            json={"current_password": "nope", "new_password": "another long one"},
            headers=csrf,
        )
    locked = web.post(
        "/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "another long one"},
        headers=csrf,
    )
    assert locked.status_code == 429


def test_turning_mail_on_later_does_not_lock_out_existing_accounts(web, monkeypatch):
    _signup(web, "owner@example.test")
    _set("signups_enabled", True)
    _signup(TestClient(app, base_url="https://testserver"), "second@example.test")
    monkeypatch.setattr(mail_links, "available", lambda: True)
    resp = TestClient(app, base_url="https://testserver").post(
        "/v1/auth/login", json={"email": "second@example.test", "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text


def test_a_lost_verification_link_can_be_sent_again(web, mailbox):
    _signup(web, "owner@example.test")
    _set("signups_enabled", True)
    _signup(TestClient(app, base_url="https://testserver"), "second@example.test")
    resent = web.post("/v1/auth/verify-email/resend", json={"email": "second@example.test"})
    assert resent.status_code == 202
    verifications = [m for m in mailbox if m[0] == "email_verification"]
    assert [m[1] for m in verifications] == ["second@example.test", "second@example.test"]
    web.post("/v1/auth/verify-email/resend", json={"email": "owner@example.test"})
    assert len([m for m in mailbox if m[0] == "email_verification"]) == 2
