"""Deleting an account makes it unusable at once, then a worker removes
everything that is the person's and nothing that is anyone else's, in
batches it can resume (api.accounts.deletion, tasks.account_deletion)."""

from __future__ import annotations

import asyncio
import datetime
import uuid

import pytest
import requests
from fastapi.testclient import TestClient

from api import crypto, db
from api.accounts import access_tokens, deletion, sessions
from api.app import app
from api.budget import cap
from api.oauth import grants
from core.payloads.blob_parts import BlobPartStore
from core.payloads.objects import PayloadStore
from tasks import account_deletion
from tests.auth_support import auth_headers
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.jobs import make_job, upload
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_board_row, make_filter, make_user, subscribe
from tests.resume_support import seed_text_resume

PASSWORD = "correct horse battery"
ADMIN = ["jobtracker-admins"]


def _browser() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def _signup(client: TestClient, email: str) -> int:
    """A password account on an instance that already has its administrator,
    so the account is not made the first one."""
    make_user(sub="resident-admin", groups=ADMIN)
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('signups_enabled', 'true'::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )
    resp = client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()["session"]["user"]["id"]


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.get("/v1/auth/session").json()["csrf_token"]}


def _delete(user_id: int, *, actor: int | None = None, batch: int = 3) -> None:
    """The request, then the worker's run, as production does them."""
    deletion.request(user_id, actor_user_id=actor or user_id)
    deletion.delete_rows(user_id, batch=batch)


def _gone(user_id: int) -> bool:
    return db.query_one("SELECT 1 FROM users WHERE id = %s", (user_id,)) is None


def _person_keys() -> list[tuple[str, str]]:
    """Every column in the schema whose foreign key names a person, read from
    the database's own catalog, so a table added later is walked too."""
    rows = db.query(
        """
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
        ORDER BY 1, 2
        """
    )
    return [(r["tbl"], r["col"]) for r in rows]


def _references(user_id: int) -> dict[str, int]:
    found = {}
    for tbl, col in _person_keys():
        row = db.query_one(f'SELECT count(*) AS n FROM {tbl} WHERE "{col}" = %s', (user_id,))
        assert row is not None
        found[f"{tbl}.{col}"] = row["n"]
    return found


def _stored_upload(user_id: int, data: bytes) -> str:
    """A resume PDF transfer with one stored part, as the upload route leaves it."""
    upload_id = uuid.uuid4()
    db.execute(
        "INSERT INTO resume_uploads (id, user_id, name, filename, size) "
        "VALUES (%s, %s, 'cv', 'cv.pdf', %s)",
        (upload_id, user_id, len(data)),
    )
    part = BlobPartStore.from_env().put(upload_id, 0, data)
    db.execute(
        "INSERT INTO resume_upload_parts (upload_id, part_index, sha256, size, verified) "
        "VALUES (%s, 0, %s, %s, true)",
        (upload_id, part.sha256, part.size),
    )
    return part.key


def _populate(user_id: int, tag: str) -> str:
    """Rows in as many of a person's tables as the routes and factories reach.
    Returns the key of the object their resume upload stored."""
    db.execute("INSERT INTO user_settings (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))
    make_filter(user_id)
    source = make_source(f"source-{tag}")
    subscribe(user_id, source)
    job = make_job(url=f"https://example.test/{tag}/1")
    make_board_row(user_id, job)
    upload(job, user_id)
    access_tokens.mint(user_id, "laptop")
    sessions.issue(user_id, user_agent="test", address="127.0.0.1")
    seed_text_resume(user_id, "resume", f"resume of {tag}")
    db.execute(
        "INSERT INTO saved_views (user_id, page, name) VALUES (%s, 'board', 'mine')", (user_id,)
    )
    db.execute(
        "INSERT INTO source_requests (user_id, url) VALUES (%s, %s)",
        (user_id, f"https://boards.example.test/{tag}"),
    )
    db.execute(
        "INSERT INTO background_entries (user_id, kind, title, body) "
        "VALUES (%s, 'experience', 'engineer', 'built things')",
        (user_id,),
    )
    db.execute(
        "INSERT INTO email_messages (user_id, provider_message_id, source) "
        "VALUES (%s, %s, 'gmail')",
        (user_id, f"message-{tag}"),
    )
    db.execute(
        "INSERT INTO user_oauth_tokens (user_id, provider, refresh_token_enc) "
        "VALUES (%s, 'google', %s)",
        (user_id, crypto.encrypt(f"refresh-{tag}")),
    )
    db.execute(
        "INSERT INTO imap_mailboxes (user_id, host, port, security, username, password_enc) "
        "VALUES (%s, 'imap.example.test', 993, 'tls', %s, %s)",
        (user_id, tag, crypto.encrypt("secret")),
    )
    db.execute(
        "INSERT INTO model_calls (purpose, batched, prompt_tokens, completion_tokens, "
        "total_tokens, cached_tokens, cost_usd, payer, user_id, key_source) "
        "VALUES ('filter', false, 10, 10, 20, 0, 1.25, 'user', %s, 'owner')",
        (user_id,),
    )
    db.execute(
        "INSERT INTO reports (job_id, kind, user_id) VALUES (%s, 'closed', %s)", (job, user_id)
    )
    return _stored_upload(user_id, f"pdf bytes of {tag}".encode())


def test_a_deleted_person_is_referenced_by_no_row_and_nobody_else_loses_one():
    victim = make_user(email="victim@example.test")
    bystander = make_user(email="bystander@example.test")
    _populate(victim, "victim")
    _populate(bystander, "bystander")
    before = _references(victim)
    bystander_before = _references(bystander)
    # The walk is not vacuous: most of the person's tables hold a row.
    assert sum(1 for n in before.values() if n) >= 15, before

    _delete(victim)

    assert {k: n for k, n in _references(victim).items() if n} == {}
    assert _references(bystander) == bystander_before
    assert _gone(victim) and not _gone(bystander)


def test_no_foreign_key_can_block_or_outlive_a_deletion():
    """Every foreign key into the rows a deletion removes either cascades,
    clears itself, or names a table the deletion empties first. A table
    added later with a plain foreign key to a person fails here, before it
    fails a deletion in production."""
    edges = db.query(
        """
        SELECT c.conrelid::regclass::text AS child, c.confrelid::regclass::text AS parent,
               c.confdeltype AS action
        FROM pg_constraint c WHERE c.contype = 'f'
        """
    )
    removed = {"users"} | set(deletion.REMOVED_FIRST)
    grew = True
    while grew:
        grew = False
        for e in edges:
            if e["parent"] in removed and e["action"] == "c" and e["child"] not in removed:
                removed.add(e["child"])
                grew = True
    blocking = sorted(
        f"{e['child']} -> {e['parent']}"
        for e in edges
        if e["parent"] in removed
        and e["action"] not in ("c", "n")
        and e["child"] not in removed
        and e["child"] not in deletion.MOVED
    )
    assert blocking == []


def test_spend_already_counted_this_week_stays_counted():
    victim = make_user()
    _populate(victim, "spender")
    for _ in range(4):
        db.execute(
            "INSERT INTO model_calls (purpose, batched, prompt_tokens, completion_tokens, "
            "total_tokens, cached_tokens, cost_usd, payer, user_id, key_source) "
            "VALUES ('filter', false, 1, 1, 2, 0, 0.5, 'user', %s, 'owner')",
            (victim,),
        )
    week = cap.instance_spend_this_week()
    assert week.spent > 0

    _delete(victim, batch=2)

    assert cap.instance_spend_this_week() == week
    kept = db.query_one(
        "SELECT count(*) AS n, sum(cost_usd) AS cost FROM model_calls "
        "WHERE user_id IS NULL AND payer = 'user'"
    )
    assert kept == {"n": 5, "cost": week.spent}


def test_the_rows_go_in_batches_and_a_crash_between_them_resumes(monkeypatch):
    victim = make_user()
    _populate(victim, "crash")
    for n in range(5):
        make_board_row(victim, make_job(url=f"https://example.test/crash/b{n}"))
        db.execute(
            "INSERT INTO model_calls (purpose, batched, prompt_tokens, completion_tokens, "
            "total_tokens, cached_tokens, cost_usd, payer, user_id, key_source) "
            "VALUES ('filter', false, 1, 1, 2, 0, 0.5, 'user', %s, 'owner')",
            (victim,),
        )
    deletion.request(victim, actor_user_id=victim)
    runs: list[int] = []
    real = db.execute_count

    def crashing(sql, params=None):
        n = real(sql, params)
        runs.append(n)
        if len(runs) == 12:
            raise RuntimeError("worker died")
        return n

    monkeypatch.setattr(deletion.db, "execute_count", crashing)
    monkeypatch.setattr(deletion, "BATCH_ROWS", 2)
    with pytest.raises(RuntimeError):
        deletion.delete_rows(victim, batch=2)
    assert not _gone(victim)

    asyncio.run(account_deletion.handle_delete_account(make_task("x"), {"user_id": victim}))

    # Several statements each touched a full batch: it went in batches.
    assert runs.count(2) >= 3
    assert _gone(victim)
    assert {k: n for k, n in _references(victim).items() if n} == {}


def test_the_request_leaves_the_account_unusable_at_once(client):
    browser = _browser()
    user_id = _signup(browser, "leaving@example.test")
    _, token = access_tokens.mint(user_id, "extension")
    other = _browser()
    other.post("/v1/auth/login", json={"email": "leaving@example.test", "password": PASSWORD})
    assert other.get("/v1/auth/session").status_code == 200

    resp = browser.post(
        "/v1/auth/account/delete",
        json={"email": "leaving@example.test", "password": PASSWORD},
        headers=_csrf(browser),
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["already"] is False

    # Before any worker has run: the row is still there, and refused.
    assert not _gone(user_id)
    assert other.get("/v1/auth/session").status_code == 401
    bearer = {"Authorization": f"Bearer {token}"}
    assert _browser().get("/v1/auth/session", headers=bearer).status_code == 401
    assert access_tokens.resolve(token) is None
    relogin = _browser().post(
        "/v1/auth/login", json={"email": "leaving@example.test", "password": PASSWORD}
    )
    assert relogin.status_code == 403
    assert relogin.json()["detail"]["code"] == "ACCOUNT_DELETED"
    sub = db.query_one("SELECT sub FROM users WHERE id = %s", (user_id,))["sub"]
    proxied = client.get("/v1/auth/session", headers=auth_headers(sub, "leaving@example.test", []))
    assert proxied.status_code == 403
    queued = db.query("SELECT payload FROM tasks WHERE kind = %s", (deletion.KIND,))
    assert queued == [{"payload": {"user_id": user_id}}]


def test_a_second_request_changes_nothing():
    victim = make_user()
    first = deletion.request(victim, actor_user_id=victim)
    second = deletion.request(victim, actor_user_id=victim)
    assert (first.already, second.already) == (False, True)
    assert second.deletion_id == first.deletion_id
    assert db.query_one("SELECT count(*) AS n FROM account_deletions") == {"n": 1}
    assert db.query_one("SELECT count(*) AS n FROM tasks WHERE kind = %s", (deletion.KIND,)) == {
        "n": 1
    }


def test_a_password_account_must_give_its_password():
    browser = _browser()
    user_id = _signup(browser, "careful@example.test")
    for body in (
        {"email": "careful@example.test"},
        {"email": "careful@example.test", "password": "not it at all"},
    ):
        resp = browser.post("/v1/auth/account/delete", json=body, headers=_csrf(browser))
        assert resp.status_code == 401, (body, resp.text)
    wrong = browser.post(
        "/v1/auth/account/delete",
        json={"email": "someone@example.test", "password": PASSWORD},
        headers=_csrf(browser),
    )
    assert wrong.status_code == 400
    assert db.query_one("SELECT deleting_at FROM users WHERE id = %s", (user_id,)) == {
        "deleting_at": None
    }


def test_an_account_without_a_password_types_its_address_from_a_recent_sign_in(client):
    make_user(sub="resident-admin", groups=ADMIN)
    db.execute("UPDATE app_config SET value = 'true'::jsonb WHERE key = 'signups_enabled'")
    headers = auth_headers("sso-person", "sso@example.test", [])
    assert client.post("/v1/users/bootstrap", headers=headers).status_code == 200
    user_id = db.query_one("SELECT id FROM users WHERE sub = 'sso-person'")["id"]
    wrong = client.post("/v1/auth/account/delete", json={"email": "other@x.test"}, headers=headers)
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "CONFIRMATION_MISMATCH"

    # A browser session of an account without a password: typed, and fresh.
    issued = sessions.issue(user_id, user_agent="test", address="127.0.0.1")
    browser = _browser()
    browser.cookies.set(sessions.COOKIE, issued.token)
    db.execute(
        "UPDATE user_sessions SET created_at = now() - interval '1 day' WHERE user_id = %s",
        (user_id,),
    )
    stale = browser.post(
        "/v1/auth/account/delete", json={"email": "SSO@example.test"}, headers=_csrf(browser)
    )
    assert stale.status_code == 403
    assert stale.json()["detail"]["code"] == "SIGN_IN_AGAIN"
    db.execute("UPDATE user_sessions SET created_at = now() WHERE user_id = %s", (user_id,))
    done = browser.post(
        "/v1/auth/account/delete", json={"email": " SSO@example.test "}, headers=_csrf(browser)
    )
    assert done.status_code == 202, done.text
    assert (
        db.query_one("SELECT deleting_at FROM users WHERE id = %s", (user_id,))["deleting_at"]
        is not None
    )


def test_an_access_token_cannot_delete_its_account():
    browser = _browser()
    user_id = _signup(browser, "device@example.test")
    _, token = access_tokens.mint(user_id, "extension")
    resp = _browser().post(
        "/v1/auth/account/delete",
        json={"email": "device@example.test", "password": PASSWORD},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    assert db.query_one("SELECT deleting_at FROM users WHERE id = %s", (user_id,)) == {
        "deleting_at": None
    }


def test_the_last_administrator_stays(client):
    only = auth_headers("only-admin", "only@example.test", ADMIN)
    assert client.post("/v1/users/bootstrap", headers=only).status_code == 200
    resp = client.post("/v1/auth/account/delete", json={"email": "only@example.test"}, headers=only)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "LAST_ADMIN"

    first = db.query_one("SELECT id FROM users WHERE sub = 'only-admin'")["id"]
    second = make_user(email="second@example.test", groups=ADMIN)
    # With two, either may go; then the one left may not, even while the
    # other's rows are still being deleted.
    deletion.request(second, actor_user_id=second)
    with pytest.raises(deletion.LastAdmin):
        deletion.request(first, actor_user_id=first)
    assert db.query_one("SELECT deleting_at FROM users WHERE id = %s", (first,)) == {
        "deleting_at": None
    }


def test_an_administrator_deletes_someone_else_and_it_is_recorded_by_id(client, admin_headers):
    admin_id = db.query_one("SELECT id FROM users WHERE sub = 'test-admin'")["id"]
    person = make_user(email="person@example.test")
    _populate(person, "person")
    make_task("run_all_filters", {"user_id": person})
    other_task = make_task("run_all_filters", {"user_id": admin_id})
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model) VALUES ('their-list', 'Their list', %s, 'p', 'h', 'm') RETURNING id",
        (person,),
    )["id"]

    own = client.delete(f"/v1/admin/users/{admin_id}", headers=admin_headers)
    assert own.status_code == 409
    assert own.json()["detail"]["code"] == "DELETE_OWN_ACCOUNT"
    plain = auth_headers("plain", "plain@example.test", [])
    client.post("/v1/users/bootstrap", headers=plain)
    assert client.delete(f"/v1/admin/users/{person}", headers=plain).status_code == 403

    resp = client.delete(f"/v1/admin/users/{person}", headers=admin_headers)
    assert resp.status_code == 202, resp.text
    assert resp.json() == {
        "user_id": person,
        "already": False,
        "boards_moved": 1,
        "boards_moved_to": admin_id,
        "cancelled_tasks": 1,
    }
    detail = client.get(f"/v1/admin/users/{person}", headers=admin_headers)
    assert detail.json()["user"]["deleting_at"] is not None
    again = client.delete(f"/v1/admin/users/{person}", headers=admin_headers)
    assert again.status_code == 202 and again.json()["already"] is True
    assert db.query_one("SELECT sponsor_user_id FROM managed_boards WHERE id = %s", (board,)) == {
        "sponsor_user_id": admin_id
    }
    assert db.query_one("SELECT status FROM tasks WHERE id = %s", (other_task,)) == {
        "status": "pending"
    }

    deletion.delete_rows(person)
    assert client.delete(f"/v1/admin/users/{person}", headers=admin_headers).status_code == 404
    record = db.query_one("SELECT * FROM account_deletions")
    assert record is not None
    assert (record["user_id"], record["actor_user_id"]) == (person, admin_id)
    assert record["rows_deleted_at"] is not None
    # Ids only: nothing in the record carries the person's address.
    assert "person@example.test" not in str(record)


def test_the_stored_objects_and_the_gmail_grant_are_removed_until_done(monkeypatch):
    victim = make_user()
    key = _populate(victim, "blobs")
    objects = PayloadStore.from_env().objects
    assert objects.read(key, 100)
    revoked: list[str] = []
    reachable = False

    def post(url, data=None, timeout=None):
        if not reachable:
            raise requests.ConnectionError("provider down")
        revoked.append(data["token"])
        resp = requests.Response()
        resp.status_code = 200
        return resp

    monkeypatch.setattr(grants.requests, "post", post)
    deletion.request(victim, actor_user_id=victim)
    asyncio.run(account_deletion.handle_delete_account(make_task("x"), {"user_id": victim}))
    with pytest.raises(FileNotFoundError):
        objects.read(key, 100)
    waiting = db.query_one("SELECT blob_keys, revocations, finished_at FROM account_deletions")
    assert waiting is not None
    assert waiting["blob_keys"] == [] and len(waiting["revocations"]) == 1
    assert waiting["finished_at"] is None

    reachable = True
    assert account_deletion.finish_deletions() == (1, 0)
    assert revoked == ["refresh-blobs"]
    done = db.query_one("SELECT revocations, finished_at FROM account_deletions")
    assert done is not None
    assert done["revocations"] == [] and isinstance(done["finished_at"], datetime.datetime)
    assert account_deletion.finish_deletions() == (0, 0)
