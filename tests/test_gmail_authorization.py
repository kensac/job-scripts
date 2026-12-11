"""Gmail authorization, gate and state behavior."""

from __future__ import annotations

import json
import os
import time
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet

from api import crypto, instance
from api.config_keys.access import GMAIL_CONNECT_GROUPS
from api.oauth.authorization import issue_state, verify_state
from api.oauth.provider import (
    ALL_GROUPS,
    GMAIL_SCOPES,
    GOOGLE,
    STATE_TTL_SECONDS,
    StateInvalid,
    connect_allowed,
    redirect_uris,
)
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.config_support import write_config
from tests.factories.users import user_id_for_subject
from tests.gmail_support import (
    CLIENT_ID,
    CLIENT_SECRET,
    REDIRECT_URI,
    allow_gmail_connection_for_groups,
)
from tests.gmail_support import google as google

# --- the scope, which must never widen -----------------------------------


def test_only_readonly_scope_is_ever_requested(google, admin_headers, client):
    """Every wider Gmail scope permits sending or deleting mail. This asserts
    the constant and the URL built from it, so widening either fails here."""
    assert GMAIL_SCOPES == ("https://www.googleapis.com/auth/gmail.readonly",)
    resp = client.post("/v1/user/gmail/authorize", json={}, headers=admin_headers)
    query = parse_qs(urlparse(resp.json()["authorization_url"]).query)
    assert query["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]


def test_authorization_url_asks_for_a_refresh_token(google, admin_headers, client):
    resp = client.post(
        "/v1/user/gmail/authorize", json={"redirect_uri": REDIRECT_URI}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    parsed = urlparse(resp.json()["authorization_url"])
    query = parse_qs(parsed.query)
    assert parsed.netloc == "accounts.google.com"
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["response_type"] == ["code"]
    # Without both of these a reconnect yields no refresh token, and every
    # connect after the first is a reconnect once the seven-day expiry bites.
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert CLIENT_SECRET not in resp.text


def test_the_redirect_is_the_callback_under_the_instance_url(google, admin_headers, client):
    resp = client.post("/v1/user/gmail/authorize", json={}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    query = parse_qs(urlparse(resp.json()["authorization_url"]).query)
    assert query["redirect_uri"] == [REDIRECT_URI]


def test_an_instance_without_a_url_offers_no_connect(google, admin_headers, client, monkeypatch):
    """Consent sent to a guessed callback could not come back, so an instance
    with no JOBTRACKER_PUBLIC_URL says Gmail is unavailable and refuses."""
    assert client.get("/v1/user/gmail/status", headers=admin_headers).json()["available"] is True
    monkeypatch.setattr(instance, "PUBLIC_URL", None)
    assert redirect_uris() == []
    status = client.get("/v1/user/gmail/status", headers=admin_headers)
    assert status.status_code == 200
    assert status.json()["available"] is False
    resp = client.post("/v1/user/gmail/authorize", json={}, headers=admin_headers)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "GMAIL_NOT_CONFIGURED"
    assert "JOBTRACKER_PUBLIC_URL" in resp.json()["detail"]["message"]


def test_unregistered_redirect_uri_is_refused(google, admin_headers, client):
    resp = client.post(
        "/v1/user/gmail/authorize",
        json={"redirect_uri": "https://evil.test/callback"},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_REDIRECT_URI"


# --- the feature gate, which must live in config -------------------------


def test_gate_is_open_to_everyone_signed_in_by_default(google, user_headers, client):
    status = client.get("/v1/user/gmail/status", headers=user_headers)
    assert status.status_code == 200
    assert status.json()["available"] is True
    assert client.post("/v1/user/gmail/authorize", json={}, headers=user_headers).status_code == 200


def test_no_oauth_client_offers_no_connect(user_headers, client, monkeypatch):
    """Open to everyone, but only once the owner has brought a client: a
    row nobody can complete would be a setup kink of its own."""
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    assert client.get("/v1/user/gmail/status", headers=user_headers).json()["available"] is False


def test_the_gate_narrows_to_named_groups(google, user_headers, client):
    allow_gmail_connection_for_groups("jobtracker-admins")
    status = client.get("/v1/user/gmail/status", headers=user_headers)
    assert status.json()["available"] is False
    assert client.post("/v1/user/gmail/authorize", json={}, headers=user_headers).status_code == 403


def test_gate_opens_by_config_not_by_deploy(google, user_headers, client):
    """The gate has to be a config change, so this proves no group name is
    compiled into the check: the same user is refused, then allowed, with
    nothing but an app_config row changing between the two calls."""
    allow_gmail_connection_for_groups("jobtracker-admins")
    assert client.post("/v1/user/gmail/authorize", json={}, headers=user_headers).status_code == 403
    allow_gmail_connection_for_groups("internal-testers")
    assert client.post("/v1/user/gmail/authorize", json={}, headers=user_headers).status_code == 200
    assert client.get("/v1/user/gmail/status", headers=user_headers).json()["available"] is True


def test_gate_wildcard_opens_it_to_everyone(google, user_headers, client):
    allow_gmail_connection_for_groups(ALL_GROUPS)
    assert client.get("/v1/user/gmail/status", headers=user_headers).json()["available"] is True


def test_gate_is_editable_through_the_admin_config_endpoint(google, admin_headers, client):
    resp = client.put(
        f"/v1/admin/config/{GMAIL_CONNECT_GROUPS.key}",
        json={"value": ["jobtracker-admins", "internal-testers"]},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert connect_allowed(["internal-testers"]) is True


def test_admin_config_rejects_the_wrong_value_shape(admin_headers, client):
    assert (
        client.put(
            f"/v1/admin/config/{GMAIL_CONNECT_GROUPS.key}",
            json={"value": True},
            headers=admin_headers,
        ).status_code
        == 400
    )
    assert (
        client.put(
            "/v1/admin/config/signups_enabled", json={"value": ["yes"]}, headers=admin_headers
        ).status_code
        == 400
    )


def test_malformed_gate_config_denies_rather_than_crashes(google, user_headers, client):
    write_config(GMAIL_CONNECT_GROUPS.key, "jobtracker-admins")
    assert client.get("/v1/user/gmail/status", headers=user_headers).json()["available"] is False


# --- state, which must be verifiable server-side -------------------------


def test_state_is_rejected_when_replayed_by_another_user(
    google, admin_headers, user_headers, client
):
    """The check that stops an attacker planting their own authorization code
    in someone else's account: the state names the user it was issued to, and
    the callback is authenticated, so the two have to agree."""
    allow_gmail_connection_for_groups("jobtracker-admins", "internal-testers")
    issued = client.post("/v1/user/gmail/authorize", json={}, headers=admin_headers)
    state = parse_qs(urlparse(issued.json()["authorization_url"]).query)["state"][0]

    resp = client.post(
        "/v1/user/gmail/callback",
        json={"code": "auth-code", "state": state},
        headers=user_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_STATE"
    assert google.token_calls == []


def test_a_non_state_ciphertext_is_rejected(google, admin_headers, client):
    """The same key encrypts users' BYO API keys. Decrypting successfully must
    not be mistaken for being a state parameter."""
    resp = client.post(
        "/v1/user/gmail/callback",
        json={"code": "auth-code", "state": crypto.encrypt("42").decode()},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_STATE"
    assert google.token_calls == []


def test_forged_state_is_rejected(google, admin_headers, client):
    forged = Fernet(Fernet.generate_key()).encrypt(
        json.dumps({"user_id": 1, "provider": "google", "redirect_uri": REDIRECT_URI}).encode()
    )
    resp = client.post(
        "/v1/user/gmail/callback",
        json={"code": "auth-code", "state": forged.decode()},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert google.token_calls == []


def test_expired_state_is_rejected(google, admin_headers, client):
    """Fernet stamps the issue time into the token, so an old state is
    rejected by the same primitive that authenticates it."""
    user_id = user_id_for_subject("test-admin")
    payload = json.dumps(
        {"user_id": user_id, "provider": "google", "redirect_uri": REDIRECT_URI}
    ).encode()
    stale = Fernet(os.environ["APP_ENCRYPTION_KEY"]).encrypt_at_time(
        payload, int(time.time()) - STATE_TTL_SECONDS - 60
    )
    resp = client.post(
        "/v1/user/gmail/callback",
        json={"code": "auth-code", "state": stale.decode()},
        headers=admin_headers,
    )
    assert resp.status_code == 400
    assert google.token_calls == []


def test_state_carrying_a_withdrawn_redirect_uri_is_rejected(google, admin_headers, monkeypatch):
    user_id = user_id_for_subject("test-admin")
    state = issue_state(user_id, GOOGLE, REDIRECT_URI)
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://moved.example")
    with pytest.raises(StateInvalid):
        verify_state(state, user_id=user_id)
