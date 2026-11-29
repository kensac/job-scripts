"""Applicant accounts on hiring sites: made once per site, owner-only, sealed."""

from __future__ import annotations

import datetime
import string

import pytest

from api import db, oauth
from api.apply import accounts
from api.mail import gmail
from core.mail.importer import ImportedMessage

WORKDAY = "https://acme.wd5.myworkdayjobs.com/en-US/External/login"


def _profile(client, headers, **facts):
    body = client.get("/v1/user/profile", headers=headers).json()
    body.update(facts)
    response = client.put("/v1/user/profile", headers=headers, json=body)
    assert response.status_code == 200, response.text


def _make(client, headers, url=WORKDAY):
    response = client.post(
        "/v1/user/apply/accounts",
        headers=headers,
        json={"url": url, "ats": "workday", "company": "Acme"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_an_account_is_made_once_per_site_at_the_alias(client, user_headers):
    _profile(client, user_headers, email="me@example.com", account_email_domain="example.org")

    made = _make(client, user_headers)
    again = _make(client, user_headers, WORKDAY.replace("/login", "/apply"))

    assert made["created"] is True and again["created"] is False
    assert made["account"]["email"] == "acme-apply@example.org"
    assert made["account"]["host"] == "acme.wd5.myworkdayjobs.com"
    assert again["password"] == made["password"]
    stored = db.query_one("SELECT password_enc FROM apply_accounts")
    assert made["password"].encode() not in bytes(stored["password_enc"])


def test_without_an_account_domain_the_profile_email_signs_up(client, user_headers):
    _profile(client, user_headers, email="me@example.com", account_email_domain="")
    assert _make(client, user_headers)["account"]["email"] == "me@example.com"


def test_no_address_at_all_is_refused(client, user_headers):
    _profile(client, user_headers, email="", account_email_domain="")
    response = client.post(
        "/v1/user/apply/accounts",
        headers=user_headers,
        json={"url": WORKDAY, "ats": "workday"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "NO_ACCOUNT_EMAIL"


def test_credentials_list_reveal_and_delete_are_the_owners_alone(
    client, user_headers, other_user_headers
):
    _profile(client, user_headers, email="me@example.com")
    made = _make(client, user_headers)
    account_id = made["account"]["id"]

    sign_in = client.get(
        "/v1/user/apply/accounts/credentials", headers=user_headers, params={"url": WORKDAY}
    )
    assert sign_in.json()["password"] == made["password"]
    listed = client.get("/v1/user/apply/accounts", headers=user_headers, params={"first": 10})
    assert [n["id"] for n in listed.json()["nodes"]] == [account_id]
    assert "password" not in listed.text and made["password"] not in listed.text

    other = other_user_headers
    assert (
        client.get(
            "/v1/user/apply/accounts/credentials", headers=other, params={"url": WORKDAY}
        ).status_code
        == 404
    )
    assert (
        client.get(f"/v1/user/apply/accounts/{account_id}/password", headers=other).status_code
        == 404
    )
    assert client.delete(f"/v1/user/apply/accounts/{account_id}", headers=other).status_code == 404
    assert (
        client.get("/v1/user/apply/accounts", headers=other, params={"first": 10}).json()[
            "total_count"
        ]
        == 0
    )

    revealed = client.get(f"/v1/user/apply/accounts/{account_id}/password", headers=user_headers)
    assert revealed.json() == {"password": made["password"]}
    assert (
        client.delete(f"/v1/user/apply/accounts/{account_id}", headers=user_headers).status_code
        == 200
    )
    assert (
        client.get(
            "/v1/user/apply/accounts/credentials", headers=user_headers, params={"url": WORKDAY}
        ).json()["detail"]["code"]
        == "NO_ACCOUNT"
    )


def test_a_sign_in_stamps_the_sign_up_it_proves(client, user_headers):
    _profile(client, user_headers, email="me@example.com")
    account_id = _make(client, user_headers)["account"]["id"]
    row = client.post(f"/v1/user/apply/accounts/{account_id}/signed-in", headers=user_headers)
    assert row.json()["signed_in_at"] and row.json()["signed_up_at"]


def test_the_list_walks_by_cursor(client, user_headers):
    _profile(client, user_headers, email="me@example.com")
    ids = [
        _make(client, user_headers, f"https://t{n}.wd1.myworkdayjobs.com/x")["account"]["id"]
        for n in range(3)
    ]
    first = client.get("/v1/user/apply/accounts", headers=user_headers, params={"first": 2}).json()
    rest = client.get(
        "/v1/user/apply/accounts",
        headers=user_headers,
        params={"first": 2, "after": first["page_info"]["end_cursor"]},
    ).json()
    assert [n["id"] for n in first["nodes"] + rest["nodes"]] == sorted(ids, reverse=True)
    assert first["total_count"] == 3


def test_passwords_meet_every_sites_rules():
    for _ in range(200):
        password = accounts.generate_password()
        assert len(password) == accounts.PASSWORD_LENGTH
        assert any(c in string.ascii_uppercase for c in password)
        assert any(c in string.ascii_lowercase for c in password)
        assert any(c in string.digits for c in password)
        assert any(c in "!@#$%^&*" for c in password)
    assert len({accounts.generate_password() for _ in range(50)}) == 50


@pytest.mark.parametrize(
    ("host", "slug"),
    [
        ("acme.wd5.myworkdayjobs.com", "acme"),
        ("careers-acme.icims.com", "acme"),
        ("jpmc.fa.oraclecloud.com", "jpmc"),
        ("careers.example.com", "careers"),
    ],
)
def test_the_alias_names_the_employer(host, slug):
    assert accounts.tenant_slug(host) == slug


@pytest.mark.parametrize(
    ("subject", "text", "code"),
    [
        ("Your verification code", "Your verification code is 482913. It expires soon.", "482913"),
        ("Oracle PIN", "Use this PIN to sign in: 7731 0000", "7731"),
        ("Welcome", "Enter 093114 to continue", "093114"),
        ("Welcome to Acme careers", "Thanks for creating an account.", None),
    ],
)
def test_codes_are_read_beside_the_word_that_names_them(subject, text, code):
    assert accounts.read_code(subject, text) == code


def test_a_verification_link_must_be_on_the_accounts_own_site():
    html = (
        '<a href="https://evil.example/verify?x=1">x</a>'
        '<a href="https://acme.wd5.myworkdayjobs.com/en-US/External/activate?token=a&amp;b=2">go</a>'
    )
    host = "acme.wd5.myworkdayjobs.com"
    assert accounts.read_link(html, "", host) == (
        "https://acme.wd5.myworkdayjobs.com/en-US/External/activate?token=a&b=2"
    )
    assert accounts.read_link('<a href="https://evil.example/verify">x</a>', "", host) is None


def _message(sent_at, subject, text):
    return ImportedMessage(
        provider_message_id="m",
        source="gmail",
        provider_thread_id=None,
        from_email="no-reply@example.com",
        from_name=None,
        to_emails=["acme-apply@example.org"],
        subject=subject,
        sent_at=sent_at,
        body_text=text,
        body_html=None,
    )


def test_verification_reads_only_mail_sent_since_the_press(client, user_headers, monkeypatch):
    _profile(client, user_headers, email="me@example.com", account_email_domain="example.org")
    account_id = _make(client, user_headers)["account"]["id"]
    pressed = datetime.datetime(2026, 11, 29, 12, 0, tzinfo=datetime.UTC)
    inbox = {
        "old": _message(pressed - datetime.timedelta(hours=1), "Your code", "code 111111"),
        "new": _message(pressed + datetime.timedelta(seconds=30), "Your code", "code 222222"),
    }
    queries = []

    def search(user_id, query, *, limit):
        queries.append(query)
        return list(inbox)

    monkeypatch.setattr(gmail, "search_message_ids", search)
    monkeypatch.setattr(gmail, "fetch_message", lambda user_id, message_id: inbox[message_id])
    got = client.get(
        f"/v1/user/apply/accounts/{account_id}/verification",
        headers=user_headers,
        params={"since": pressed.isoformat()},
    ).json()
    assert got == {"status": "found", "code": "222222", "link": None, "reason": None}
    assert queries == ["to:acme-apply@example.org newer_than:1d"]

    del inbox["new"]
    waiting = client.get(
        f"/v1/user/apply/accounts/{account_id}/verification",
        headers=user_headers,
        params={"since": pressed.isoformat()},
    ).json()
    assert waiting["status"] == "waiting"


def test_verification_without_a_mailbox_says_why(client, user_headers, monkeypatch):
    _profile(client, user_headers, email="me@example.com")
    account_id = _make(client, user_headers)["account"]["id"]

    def not_connected(user_id, query, *, limit):
        raise oauth.NotConnected("no grant")

    monkeypatch.setattr(gmail, "search_message_ids", not_connected)
    got = client.get(
        f"/v1/user/apply/accounts/{account_id}/verification",
        headers=user_headers,
        params={"since": "2026-11-29T12:00:00Z"},
    ).json()
    assert got["status"] == "unavailable" and got["reason"] == "MAIL_NOT_CONNECTED"
