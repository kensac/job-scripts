"""GET /admin/setup: each item reads what decides it, `ready` is every
required item done, and no secret the instance holds ever leaves it."""

from __future__ import annotations

import datetime

import pytest

from api import db, embedding_settings, instance, outbound_mail
from api.accounts import access_tokens
from api.oauth.provider import GOOGLE
from core.providers import registry
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.sources import make_source
from tests.factories.users import subscribe, user_id_for_subject

SECRET = "sk-very-secret-value"
URL = "https://jobs.example.test"


@pytest.fixture
def bare(monkeypatch):
    """An instance as compose up leaves it: no address, no keys, no mail."""
    for p in registry.PROVIDERS.values():
        monkeypatch.delenv(p.api_key_env, raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(instance, "PUBLIC_URL", None)
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "MAIL_FROM"):
        monkeypatch.setattr(outbound_mail, name, "")


def _items(client, headers) -> tuple[bool, dict[str, dict]]:
    resp = client.get("/v1/admin/setup", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body["ready"], {item["key"]: item for item in body["items"]}


def _live_worker() -> None:
    db.execute("INSERT INTO worker_status (name, last_seen) VALUES ('w1', now())")


def test_only_an_administrator_reads_it(client, user_headers):
    resp = client.get("/v1/admin/setup", headers=user_headers)
    assert resp.status_code == 403


def test_a_fresh_instance_lists_every_item_to_do_in_order(client, admin_headers, bare):
    ready, items = _items(client, admin_headers)
    assert not ready
    assert list(items) == [
        "public_url",
        "worker",
        "model_key",
        "spend_cap",
        "sources",
        "following",
        "mail",
        "mailbox",
        "extension",
        "browser",
        "embeddings",
    ]
    for key in ("public_url", "worker", "model_key", "sources", "following"):
        assert items[key]["status"] == "todo", key
        assert items[key]["required"] is True
        assert items[key]["fix"]
    assert "JOBTRACKER_PUBLIC_URL" in items["public_url"]["fix"]
    assert "OPENAI_API_KEY" in items["model_key"]["fix"]
    assert items["model_key"]["where"] == "environment"
    assert items["model_key"]["href"] is None
    # The default cap is on, so it is done from the start.
    assert items["spend_cap"]["status"] == "done"
    assert items["spend_cap"]["fix"] is None
    assert items["mail"]["required"] is False
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "JOBTRACKER_MAIL_FROM"):
        assert name in items["mail"]["fix"]
    # No Google client: the mailbox says IMAP, and how to turn Gmail on.
    assert "IMAP" in items["mailbox"]["fix"]
    assert "GOOGLE_OAUTH_CLIENT_ID" in items["mailbox"]["fix"]
    assert items["mailbox"]["href"] == "/settings"
    assert items["extension"]["href"] == "/extension"


def test_a_set_up_instance_is_ready_and_names_no_secret(client, admin_headers, bare, monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", URL)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", SECRET)
    monkeypatch.setattr(outbound_mail, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(outbound_mail, "SMTP_USER", "relay")
    monkeypatch.setattr(outbound_mail, "SMTP_PASS", SECRET)
    monkeypatch.setattr(outbound_mail, "MAIL_FROM", "jobs@example.test")
    _live_worker()
    source = make_source("acme")
    admin = user_id_for_subject("test-admin")
    subscribe(admin, source)

    resp = client.get("/v1/admin/setup", headers=admin_headers)
    assert SECRET not in resp.text
    ready, items = _items(client, admin_headers)
    assert ready
    for key in ("public_url", "worker", "model_key", "spend_cap", "sources", "following", "mail"):
        assert items[key]["status"] == "done", key
        assert items[key]["fix"] is None
    assert URL in items["public_url"]["detail"]
    assert "openai" in items["model_key"]["detail"]
    # Optional items left undone do not hold readiness back.
    assert items["extension"]["status"] == "todo"
    assert items["mailbox"]["fix"].startswith("Connect Gmail")


def test_spend_cap_off_or_ai_paused_needs_attention(client, admin_headers, bare, set_config):
    set_config("weekly_spend_cap_usd", 0)
    _, items = _items(client, admin_headers)
    assert items["spend_cap"]["status"] == "attention"
    assert items["spend_cap"]["href"] == "/admin/config?q=weekly_spend_cap_usd"

    set_config("weekly_spend_cap_usd", 20)
    set_config("ai_paused", True)
    _, items = _items(client, admin_headers)
    assert items["spend_cap"]["status"] == "attention"
    assert items["spend_cap"]["href"] == "/admin/config?q=ai_paused"


def test_the_mailbox_is_the_administrators_own(client, admin_headers, user_headers, bare):
    admin = user_id_for_subject("test-admin")
    other = user_id_for_subject("test-user")
    db.execute(
        "INSERT INTO user_oauth_tokens (user_id, provider, refresh_token_enc, scopes, "
        "account_email) VALUES (%s, %s, %s, %s, %s)",
        (other, GOOGLE, b"enc", [], "someone@example.test"),
    )
    _, items = _items(client, admin_headers)
    assert items["mailbox"]["status"] == "todo"

    db.execute(
        "INSERT INTO user_oauth_tokens (user_id, provider, refresh_token_enc, scopes, "
        "account_email, invalid_at) VALUES (%s, %s, %s, %s, %s, now())",
        (admin, GOOGLE, b"enc", [], "admin@example.test"),
    )
    _, items = _items(client, admin_headers)
    assert items["mailbox"]["status"] == "attention"

    db.execute("UPDATE user_oauth_tokens SET invalid_at = NULL WHERE user_id = %s", (admin,))
    _, items = _items(client, admin_headers)
    assert items["mailbox"]["status"] == "done"
    assert "admin@example.test" in items["mailbox"]["detail"]


def test_an_imap_mailbox_whose_password_was_refused_needs_attention(client, admin_headers, bare):
    admin = user_id_for_subject("test-admin")
    connected = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)
    db.execute(
        "INSERT INTO imap_mailboxes (user_id, host, port, security, username, password_enc, "
        "connected_at) VALUES (%s, 'imap.example.test', 993, 'tls', 'me', %s, %s)",
        (admin, b"enc", connected),
    )
    _, items = _items(client, admin_headers)
    assert items["mailbox"]["status"] == "done"
    assert "IMAP" in items["mailbox"]["detail"]

    db.execute("UPDATE imap_mailboxes SET auth_failed_at = now() WHERE user_id = %s", (admin,))
    _, items = _items(client, admin_headers)
    assert items["mailbox"]["status"] == "attention"


def test_a_live_token_is_a_paired_extension(client, admin_headers, bare):
    admin = user_id_for_subject("test-admin")
    token_id, _ = access_tokens.mint(admin, "Extension in Chrome")
    _, items = _items(client, admin_headers)
    assert items["extension"]["status"] == "done"

    db.execute("UPDATE access_tokens SET revoked_at = now() WHERE id = %s", (token_id,))
    _, items = _items(client, admin_headers)
    assert items["extension"]["status"] == "todo"


def test_an_unpriced_embedding_model_points_at_model_prices(
    client, admin_headers, bare, set_config, monkeypatch
):
    set_config("embedding_endpoint", {"url": "http://emb.test/v1", "model": "local-embed"})
    monkeypatch.setattr(embedding_settings, "_url_read", None)
    _, items = _items(client, admin_headers)
    assert items["embeddings"]["status"] == "attention"
    assert items["embeddings"]["href"] == "/admin/model-prices"

    db.execute("INSERT INTO model_prices (model, rate_in, rate_out) VALUES ('local-embed', 0, 0)")
    _live_worker()
    _, items = _items(client, admin_headers)
    assert items["embeddings"]["status"] == "done"
