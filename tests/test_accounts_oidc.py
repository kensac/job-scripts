"""Signing in through an OpenID Connect provider, against a provider faked at
its HTTP edge: a real RSA key signs real ID tokens, and the API verifies them
with the same code it runs against a real provider."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from api import db, identity, instance, outbound_mail
from api.accounts import federation, oidc, sessions
from api.app import app
from tests.auth_support import auth_headers
from tests.client_support import client as client

ISSUER = "https://idp.example.test/application/o/tracker/"
PUBLIC = "https://tracker.example.test"


class FakeProvider:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.claims: dict = {}
        self.nonce_override: str | None = None
        self.token_requests: list[dict] = []
        self.pending: dict[str, str] = {}
        # How the next ID token is signed, when not with the RSA key.
        self.signing: tuple[str, str | None] | None = None
        self.document: dict = {}

    def id_token(self, nonce: str) -> str:
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": "client-1",
            "iat": now,
            "exp": now + 300,
            "nonce": self.nonce_override or nonce,
            "sub": "subject-1",
            "email": "person@example.test",
            "name": "Person",
        } | self.claims
        if self.signing is not None:
            algorithm, secret = self.signing
            return jwt.encode(claims, secret, algorithm=algorithm)
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def idp(monkeypatch):
    fake = FakeProvider()
    monkeypatch.setattr(instance, "PUBLIC_URL", PUBLIC)
    document = {
        "issuer": ISSUER,
        "authorization_endpoint": "https://idp.example.test/authorize",
        "token_endpoint": "https://idp.example.test/token",
        "jwks_uri": "https://idp.example.test/jwks",
    }
    fake.document = document
    keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=fake.key.public_key())
    )
    discovered = oidc._Discovered(document=document, keys=keys, at=time.monotonic())  # type: ignore[arg-type]
    monkeypatch.setattr(oidc, "_discover", lambda _provider: discovered)

    def token_endpoint(url, data, auth, headers, timeout):
        fake.token_requests.append({"data": data, "auth": auth})
        return SimpleNamespace(
            status_code=200, json=lambda: {"id_token": fake.id_token(fake.pending["nonce"])}
        )

    monkeypatch.setattr(oidc.httpx, "post", token_endpoint)
    _configure(monkeypatch)
    return fake


def _configure(monkeypatch, **fields):
    provider = oidc.Provider(
        id="idp",
        name="Identity",
        issuer=ISSUER.rstrip("/"),
        client_id="client-1",
        client_secret="secret-1",  # noqa: S106
        scopes="openid email profile",
        groups_claim=fields.get("groups_claim", ""),
        admin_group=fields.get("admin_group", ""),
        user_group=fields.get("user_group", ""),
        proxy_subjects=fields.get("proxy_subjects", False),
    )
    monkeypatch.setattr(oidc, "PROVIDERS", {"idp": provider})


def _browser() -> TestClient:
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _set(key: str, value) -> None:
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (%s, %s::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, json.dumps(value)),
    )


def _sign_in(browser, idp, *, return_to="/board", link=False, state=None, invite=None):
    if link:
        csrf = browser.get("/v1/auth/session").json()["csrf_token"]
        started = browser.post(
            "/v1/auth/oidc/idp/link", json={"return_to": return_to}, headers={"X-CSRF-Token": csrf}
        )
        assert started.status_code == 200, started.text
        location = started.json()["authorization_url"]
    else:
        params = {"return_to": return_to} | ({"invite": invite} if invite else {})
        started = browser.get("/v1/auth/oidc/idp/start", params=params)
        assert started.status_code == 303, started.text
        location = started.headers["location"]
    query = parse_qs(urlsplit(location).query)
    idp.pending["nonce"] = query["nonce"][0]
    return browser.get(
        "/v1/auth/oidc/idp/callback",
        params={"code": "code-1", "state": state or query["state"][0]},
    )


def _error(resp) -> str:
    assert resp.status_code == 303
    return parse_qs(urlsplit(resp.headers["location"]).query)["error"][0]


def test_start_sends_pkce_state_and_nonce_to_the_provider(idp):
    started = _browser().get("/v1/auth/oidc/idp/start")
    location = urlsplit(started.headers["location"])
    assert (
        f"{location.scheme}://{location.netloc}{location.path}"
        == "https://idp.example.test/authorize"
    )
    query = parse_qs(location.query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [f"{PUBLIC}/api/v1/auth/oidc/idp/callback"]
    assert query["state"][0] and query["nonce"][0] and query["code_challenge"][0]
    assert "jt_oidc=" in started.headers["set-cookie"]


def test_the_first_sign_in_creates_the_administrator_and_signs_in(idp):
    browser = _browser()
    done = _sign_in(browser, idp)
    assert done.headers["location"] == f"{PUBLIC}/board"
    me = browser.get("/v1/auth/session").json()
    assert me["user"]["email"] == "person@example.test"
    assert me["user"]["is_admin"] is True
    assert db.query("SELECT kind, issuer, subject FROM user_identities") == [
        {"kind": "oidc", "issuer": ISSUER.rstrip("/"), "subject": "subject-1"}
    ]
    # The code was redeemed with the PKCE verifier and the client's secret.
    sent = idp.token_requests[0]
    assert sent["data"]["code_verifier"] and sent["auth"] == ("client-1", "secret-1")


def test_a_second_sign_in_reaches_the_same_person(idp):
    _sign_in(_browser(), idp)
    _sign_in(_browser(), idp)
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1


def test_a_person_the_proxy_created_is_found_by_subject(client, idp, monkeypatch):
    _configure(monkeypatch, proxy_subjects=True)
    proxied = auth_headers("subject-1", "elsewhere@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=proxied).status_code == 200
    browser = _browser()
    _sign_in(browser, idp)
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1
    assert browser.get("/v1/auth/session").json()["user"]["sub"] == "subject-1"


def test_without_the_declaration_the_proxy_subject_links_nothing(client, idp, monkeypatch):
    proxied = auth_headers("subject-1", "elsewhere@example.test", [])
    client.post("/v1/users/bootstrap", headers=proxied)
    closed = _sign_in(_browser(), idp)
    assert _error(closed) == "SIGNUPS_DISABLED"


def test_an_account_built_by_the_provider_answers_the_proxy_too(client, idp, monkeypatch):
    _configure(monkeypatch, proxy_subjects=True)
    _sign_in(_browser(), idp)
    proxied = auth_headers("subject-1", "person@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=proxied).status_code == 200
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1


def test_a_matching_email_never_links_an_account(web_owner, idp):
    _set("signups_enabled", True)
    _sign_in(_browser(), idp)
    rows = db.query("SELECT user_id, kind FROM user_identities ORDER BY id")
    assert len({r["user_id"] for r in rows}) == 2


@pytest.fixture
def web_owner():
    """A password account holding the email the provider will send."""
    browser = TestClient(app, base_url="https://testserver")
    resp = browser.post(
        "/v1/auth/signup",
        json={"email": "person@example.test", "password": "a long password"},
    )
    assert resp.status_code == 200, resp.text
    return browser


def test_a_forged_state_or_nonce_is_refused(idp):
    assert _error(_sign_in(_browser(), idp, state="forged")) == "SIGN_IN_EXPIRED"
    idp.nonce_override = "someone-elses"
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_UNAVAILABLE"
    assert db.query("SELECT id FROM users") == []


def test_a_token_from_another_audience_is_refused(idp):
    idp.claims = {"aud": "another-client"}
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_UNAVAILABLE"


def test_the_return_path_stays_inside_the_app(idp):
    done = _sign_in(_browser(), idp, return_to="//evil.example/x")
    assert done.headers["location"] == f"{PUBLIC}/"


def test_the_admin_group_claim_decides_administration(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups", admin_group="ops")
    _set("signups_enabled", True)
    _set("groups_follow_identity_provider", True)
    f_first = _browser()
    idp.claims = {"sub": "first", "groups": []}
    _sign_in(f_first, idp)  # the first account, made admin by the instance
    idp.claims = {"sub": "first", "groups": ["staff"]}
    _sign_in(f_first, idp)
    me = f_first.get("/v1/auth/session").json()["user"]
    assert me["groups"] == ["staff"] and me["is_admin"] is False
    idp.claims = {"sub": "first", "groups": ["staff", "ops"]}
    _sign_in(f_first, idp)
    me = f_first.get("/v1/auth/session").json()["user"]
    # The claim is stored as sent, and the mapped value adds the admin group.
    assert me["groups"] == sorted(["staff", "ops", identity.GRANTED_ADMIN_GROUP])
    assert me["is_admin"] is True


def test_the_user_group_gates_sign_in_and_admits_new_people(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups", user_group="tracker")
    idp.claims = {"sub": "first", "groups": ["tracker"]}
    _sign_in(_browser(), idp)  # the first account
    idp.claims = {"sub": "outsider", "groups": ["other"]}
    assert _error(_sign_in(_browser(), idp)) == "NOT_IN_USER_GROUP"
    idp.claims = {"sub": "member", "groups": ["tracker"]}
    member = _browser()
    done = _sign_in(member, idp)
    assert done.headers["location"] == f"{PUBLIC}/board"
    assert member.get("/v1/auth/session").status_code == 200


def test_a_signed_in_person_adds_a_provider_to_their_account(web_owner, idp):
    web_owner.follow_redirects = False
    done = _sign_in(web_owner, idp, link=True)
    assert done.headers["location"] == f"{PUBLIC}/board"
    rows = db.query("SELECT user_id, kind FROM user_identities ORDER BY id")
    assert [r["kind"] for r in rows] == ["password", "oidc"]
    assert len({r["user_id"] for r in rows}) == 1
    listed = web_owner.get("/v1/auth/identities", params={"first": 10}).json()
    assert [n["provider"] for n in listed["nodes"]] == [None, "idp"]


def test_a_link_ends_with_the_session_that_started_it(web_owner, idp):
    web_owner.follow_redirects = False
    csrf = web_owner.get("/v1/auth/session").json()["csrf_token"]
    started = web_owner.post(
        "/v1/auth/oidc/idp/link", json={}, headers={"X-CSRF-Token": csrf}
    ).json()
    query = parse_qs(urlsplit(started["authorization_url"]).query)
    idp.pending["nonce"] = query["nonce"][0]
    db.execute("UPDATE user_sessions SET revoked_at = now()")
    done = web_owner.get(
        "/v1/auth/oidc/idp/callback", params={"code": "code-1", "state": query["state"][0]}
    )
    assert _error(done) == "SIGN_IN_EXPIRED"
    assert db.query("SELECT kind FROM user_identities") == [{"kind": "password"}]


def test_an_identity_held_by_someone_else_is_not_linked(web_owner, idp):
    _set("signups_enabled", True)
    _sign_in(_browser(), idp)  # someone else already signs in with subject-1
    web_owner.follow_redirects = False
    assert _error(_sign_in(web_owner, idp, link=True)) == "IDENTITY_TAKEN"


def test_the_last_way_in_cannot_be_removed(web_owner, idp):
    web_owner.follow_redirects = False
    _sign_in(web_owner, idp, link=True)
    csrf = {"X-CSRF-Token": web_owner.get("/v1/auth/session").json()["csrf_token"]}
    ids = [
        n["id"] for n in web_owner.get("/v1/auth/identities", params={"first": 10}).json()["nodes"]
    ]
    assert web_owner.delete(f"/v1/auth/identities/{ids[0]}", headers=csrf).status_code == 200
    last = web_owner.delete(f"/v1/auth/identities/{ids[1]}", headers=csrf)
    assert last.status_code == 409
    assert last.json()["detail"]["code"] == "LAST_IDENTITY"


def test_password_sign_in_off_keeps_it_for_administrators(web_owner, idp):
    _set("signups_enabled", True)
    second = TestClient(app, base_url="https://testserver")
    second.post(
        "/v1/auth/signup", json={"email": "two@example.test", "password": "a long password"}
    )
    _set("password_login_enabled", False)
    refused = second.post(
        "/v1/auth/login", json={"email": "two@example.test", "password": "a long password"}
    )
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "PASSWORD_LOGIN_DISABLED"
    admin = web_owner.post(
        "/v1/auth/login", json={"email": "person@example.test", "password": "a long password"}
    )
    assert admin.status_code == 200
    listed = web_owner.get("/v1/auth/providers").json()
    assert listed["password"]["enabled"] is False
    assert listed["auto_redirect"] == "idp"
    assert listed["providers"] == [
        {"id": "idp", "name": "Identity", "start_path": "/v1/auth/oidc/idp/start"}
    ]


def test_without_a_public_url_no_provider_is_offered(idp, monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "")
    assert _browser().get("/v1/auth/oidc/idp/start").status_code == 404
    assert _browser().get("/v1/auth/providers").json()["providers"] == []


def test_session_cookie_is_not_issued_when_linking(web_owner, idp):
    web_owner.follow_redirects = False
    before = db.query_one("SELECT count(*) AS n FROM user_sessions")["n"]
    _sign_in(web_owner, idp, link=True)
    assert db.query_one("SELECT count(*) AS n FROM user_sessions")["n"] == before
    assert sessions.COOKIE in web_owner.cookies


def test_linking_from_another_site_is_refused(web_owner, idp):
    resp = web_owner.post(
        "/v1/auth/oidc/idp/link", json={}, headers={"Origin": "https://evil.example"}
    )
    assert resp.status_code == 403


def test_a_groups_claim_without_a_mapping_keeps_the_first_administrator(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups")
    _set("groups_follow_identity_provider", True)
    browser = _browser()
    idp.claims = {"groups": ["staff"]}
    _sign_in(browser, idp)
    _sign_in(browser, idp)
    me = browser.get("/v1/auth/session").json()["user"]
    assert me["is_admin"] is True
    assert "staff" in me["groups"]


def test_a_token_endpoint_answering_html_fails_the_sign_in_cleanly(idp, monkeypatch):
    def html(url, data, auth, headers, timeout):
        def broken():
            raise ValueError("not json")

        return SimpleNamespace(status_code=200, json=broken)

    monkeypatch.setattr(oidc.httpx, "post", html)
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_UNAVAILABLE"


def test_an_unreadable_secret_file_drops_only_that_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBTRACKER_OIDC_PROVIDERS", "good,bad")
    for pid in ("GOOD", "BAD"):
        monkeypatch.setenv(f"JOBTRACKER_OIDC_{pid}_ISSUER", "https://idp.example.test")
        monkeypatch.setenv(f"JOBTRACKER_OIDC_{pid}_CLIENT_ID", "c")
    monkeypatch.setenv("JOBTRACKER_OIDC_GOOD_CLIENT_SECRET", "s")
    monkeypatch.setenv("JOBTRACKER_OIDC_BAD_CLIENT_SECRET_FILE", str(tmp_path / "missing"))
    assert set(oidc._load()) == {"good"}


def test_a_provider_no_longer_configured_does_not_count_as_a_way_in(web_owner, idp, monkeypatch):
    web_owner.follow_redirects = False
    _sign_in(web_owner, idp, link=True)
    monkeypatch.setattr(oidc, "PROVIDERS", {})
    csrf = {"X-CSRF-Token": web_owner.get("/v1/auth/session").json()["csrf_token"]}
    nodes = web_owner.get("/v1/auth/identities", params={"first": 10}).json()["nodes"]
    password_id = next(n["id"] for n in nodes if n["kind"] == "password")
    resp = web_owner.delete(f"/v1/auth/identities/{password_id}", headers=csrf)
    assert resp.status_code == 409


def test_an_invite_admits_a_new_person_through_a_provider(web_owner, idp, monkeypatch):
    monkeypatch.setattr(outbound_mail, "configured", lambda: False)
    csrf = {"X-CSRF-Token": web_owner.get("/v1/auth/session").json()["csrf_token"]}
    created = web_owner.post(
        "/v1/admin/invites", json={"email": "invited@example.test"}, headers=csrf
    ).json()
    token = created["invite_url"].split("invite=", 1)[1]
    idp.claims = {"sub": "stranger", "email": "stranger@example.test"}
    assert _error(_sign_in(_browser(), idp, invite=token)) == "INVITE_INVALID"
    idp.claims = {"sub": "invited", "email": "Invited@Example.test"}
    assert _error(_sign_in(_browser(), idp)) == "SIGNUPS_DISABLED"
    done = _sign_in(_browser(), idp, invite=token)
    assert done.headers["location"] == f"{PUBLIC}/board"
    assert db.query_one("SELECT used_by FROM invites")["used_by"] is not None
    idp.claims = {"sub": "someone-else"}
    assert _error(_sign_in(_browser(), idp, invite=token)) == "INVITE_INVALID"


def test_every_request_to_the_provider_names_the_client(monkeypatch):
    # A provider behind a bot filter answers urllib's default agent with a 403,
    # which broke sign-in at the signing-key fetch after the provider had
    # already issued a code.
    _configure(monkeypatch)
    provider = oidc.PROVIDERS["idp"]
    seen: dict = {}

    def discovery(url, headers, timeout):
        seen["discovery"] = headers
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "issuer": ISSUER,
                "authorization_endpoint": "https://idp.example.test/authorize",
                "token_endpoint": "https://idp.example.test/token",
                "jwks_uri": "https://idp.example.test/jwks",
            },
        )

    def key_client(uri, lifespan, headers):
        seen["keys"] = headers
        return SimpleNamespace()

    monkeypatch.setattr(oidc.httpx, "get", discovery)
    monkeypatch.setattr(oidc.jwt, "PyJWKClient", key_client)
    monkeypatch.setattr(oidc, "_discovered", {})
    oidc._discover(provider)
    assert seen["discovery"]["User-Agent"] == oidc.USER_AGENT
    assert seen["keys"]["User-Agent"] == oidc.USER_AGENT
    assert not oidc.USER_AGENT.startswith("Python-urllib")


def test_the_token_request_names_the_client(idp, monkeypatch):
    sent: dict = {}
    original = oidc.httpx.post

    def token_endpoint(url, data, auth, headers, timeout):
        sent.update(headers)
        return original(url, data=data, auth=auth, headers=headers, timeout=timeout)

    monkeypatch.setattr(oidc.httpx, "post", token_endpoint)
    _sign_in(_browser(), idp)
    assert sent["User-Agent"] == oidc.USER_AGENT


def test_a_nonce_that_is_not_ascii_fails_the_sign_in_cleanly(idp):
    idp.nonce_override = "n\u00f6nce"
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_UNAVAILABLE"


@pytest.mark.parametrize(
    "document",
    [
        ["not", "an", "object"],
        "a string",
        {
            "issuer": 7,
            "authorization_endpoint": "https://idp.example.test/authorize",
            "token_endpoint": "https://idp.example.test/token",
            "jwks_uri": "https://idp.example.test/jwks",
        },
    ],
)
def test_a_discovery_document_of_the_wrong_shape_fails_the_sign_in_cleanly(monkeypatch, document):
    monkeypatch.setattr(instance, "PUBLIC_URL", PUBLIC)
    monkeypatch.setattr(oidc, "_discovered", {})
    monkeypatch.setattr(
        oidc.httpx,
        "get",
        lambda url, headers, timeout: SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: document
        ),
    )
    _configure(monkeypatch)
    assert _error(_browser().get("/v1/auth/oidc/idp/start")) == "PROVIDER_UNAVAILABLE"


def test_the_web_app_words_every_failure_a_sign_in_returns_with():
    web = Path(__file__).resolve().parents[1] / "web"
    words = (web / "lib/identity/words.ts").read_text(encoding="utf-8")
    worded = set(re.findall(r"'([A-Z_]+)'", words.split("const WORDED", 1)[1].split("]", 1)[0]))
    messages = json.loads((web / "messages/en.json").read_text(encoding="utf-8"))["AuthErrors"]
    codes = set(get_args(federation.Failure))
    assert codes - worded == set()
    assert codes - messages.keys() == set()


def test_a_token_signed_with_the_client_secret_is_accepted_when_advertised(idp):
    idp.document["id_token_signing_alg_values_supported"] = ["RS256", "HS256"]
    idp.signing = ("HS256", "secret-1")
    done = _sign_in(_browser(), idp)
    assert done.headers["location"] == f"{PUBLIC}/board"
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1


def test_an_unsigned_token_is_refused_even_when_advertised(idp):
    idp.document["id_token_signing_alg_values_supported"] = ["RS256", "none"]
    idp.signing = ("none", None)
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_UNAVAILABLE"
    assert db.query("SELECT id FROM users") == []


def test_an_algorithm_the_provider_does_not_advertise_is_refused(idp):
    idp.signing = ("HS256", "secret-1")
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_MISCONFIGURED"
    assert db.query("SELECT id FROM users") == []


def test_a_provider_publishing_no_keys_says_it_is_misconfigured(idp, monkeypatch, caplog):
    def no_keys(_token):
        raise jwt.PyJWKClientError("The JWK Set did not contain any keys")

    monkeypatch.setattr(
        oidc,
        "_discover",
        lambda _provider: oidc._Discovered(
            document=idp.document,
            keys=SimpleNamespace(get_signing_key_from_jwt=no_keys),  # type: ignore[arg-type]
            at=time.monotonic(),
        ),
    )
    assert _error(_sign_in(_browser(), idp)) == "PROVIDER_MISCONFIGURED"
    assert "did not contain any keys" in caplog.text
    assert "HS256" in caplog.text


def _member(idp, groups: list[str]) -> TestClient:
    """A second person, created by signing in with these groups after the
    first account (the administrator the instance makes) exists."""
    _sign_in(_browser(), idp)
    _set("signups_enabled", True)
    idp.claims = {"sub": "member", "email": "member@example.test", "groups": groups}
    browser = _browser()
    _sign_in(browser, idp)
    return browser


def _stored_groups(email: str) -> list[str]:
    return db.query_one("SELECT groups FROM users WHERE email = %s", (email,))["groups"]


def test_the_claim_gives_a_new_account_its_groups(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups")
    member = _member(idp, ["staff", "family"])
    assert member.get("/v1/auth/session").json()["user"]["groups"] == ["family", "staff"]


def test_after_creation_the_claim_leaves_an_administrators_edit(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups")
    _member(idp, ["staff"])
    db.execute("UPDATE users SET groups = %s WHERE email = 'member@example.test'", (["family"],))
    idp.claims = {"sub": "member", "email": "member@example.test", "groups": ["other"]}
    _sign_in(_browser(), idp)
    assert _stored_groups("member@example.test") == ["family"]


def test_with_groups_following_the_provider_the_claim_replaces_them(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups")
    _member(idp, ["staff"])
    _set("groups_follow_identity_provider", True)
    db.execute("UPDATE users SET groups = %s WHERE email = 'member@example.test'", (["family"],))
    idp.claims = {"sub": "member", "email": "member@example.test", "groups": ["other"]}
    _sign_in(_browser(), idp)
    assert _stored_groups("member@example.test") == ["other"]


def test_the_admin_group_mapping_makes_a_new_account_an_administrator(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups", admin_group="ops")
    member = _member(idp, ["ops"])
    me = member.get("/v1/auth/session").json()["user"]
    assert me["groups"] == sorted(["ops", identity.GRANTED_ADMIN_GROUP])
    assert me["is_admin"] is True


@pytest.mark.parametrize("follow", [False, True])
def test_a_claim_group_named_like_an_admin_group_grants_nothing(idp, monkeypatch, caplog, follow):
    """Without an ADMIN_GROUP mapping, a provider group that shares an admin
    group's name is dropped, at creation and at every later sign-in, and the
    collision is logged once."""
    monkeypatch.setattr(federation, "_warned_collisions", set())
    _configure(monkeypatch, groups_claim="groups")
    _set("groups_follow_identity_provider", follow)
    admin = identity.GRANTED_ADMIN_GROUP
    member = _member(idp, [admin, "staff"])
    me = member.get("/v1/auth/session").json()["user"]
    assert me["groups"] == ["staff"] and me["is_admin"] is False
    _sign_in(member, idp)
    me = member.get("/v1/auth/session").json()["user"]
    assert me["groups"] == ["staff"] and me["is_admin"] is False
    assert caplog.text.count("named like this instance's admin groups") == 1


def test_a_mapped_provider_still_drops_an_admin_named_group(idp, monkeypatch):
    _configure(monkeypatch, groups_claim="groups", admin_group="ops")
    member = _member(idp, [identity.GRANTED_ADMIN_GROUP, "staff"])
    me = member.get("/v1/auth/session").json()["user"]
    assert me["groups"] == ["staff"] and me["is_admin"] is False
