"""Connecting an IMAP mailbox, syncing it, and what the person is shown.

Against Dovecot and the real database (tests/imap_support.py): the cursor
writes, the dedupe against mail from other sources, and the states derived
from recorded failures are the subject, and none of them can be checked
against a fake that the same hand wrote.
"""

from __future__ import annotations

import pytest

from api import crypto, db
from api.mail import imap, imap_accounts
from api.mail import store as mail_store
from core.mail.importer.message import ImportedMessage
from tasks.mail import imap_sync
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.config_support import write_config
from tests.factories.users import user_id_for_subject
from tests.imap_support import mailbox as mailbox
from tests.imap_support import message


@pytest.fixture(autouse=True)
def _quiet_progress(monkeypatch):
    monkeypatch.setattr(imap_sync, "set_progress", lambda *a, **k: None)


def _connect(client, headers, mailbox, **extra) -> dict:
    resp = client.post("/v1/user/imap", json=mailbox.credentials(**extra), headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _status(client, headers) -> dict:
    resp = client.get("/v1/user/imap/status", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _messages(user_id: int) -> list[dict]:
    return db.query(
        "SELECT provider_message_id, source, subject FROM email_messages "
        "WHERE user_id = %s ORDER BY provider_message_id",
        (user_id,),
    )


def _admin() -> int:
    return user_id_for_subject("test-admin")


# --- connecting ------------------------------------------------------------


def test_connect_stores_the_password_encrypted_and_starts_a_sync(mailbox, client, admin_headers):
    status = _connect(client, admin_headers, mailbox)
    assert status["connected"] is True
    assert status["state"] == "pending"
    assert status["folders"] == [
        {
            "name": "INBOX",
            "state": "pending",
            "error": None,
            "uidvalidity_changed_at": None,
            "sweep_completed_at": None,
        }
    ]
    assert "password" not in status
    row = db.query_one("SELECT password_enc FROM imap_mailboxes WHERE user_id = %s", (_admin(),))
    assert mailbox.password.encode() not in bytes(row["password_enc"])
    assert crypto.decrypt(row["password_enc"]) == mailbox.password
    task = db.query_one("SELECT payload FROM tasks WHERE kind = 'sync_imap'")
    assert task["payload"] == {"user_id": _admin()}


def test_the_test_route_lists_folders_and_stores_nothing(mailbox, client, admin_headers):
    mailbox.create("Jobs")
    resp = client.post(
        "/v1/user/imap/test", json=mailbox.credentials("starttls"), headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert {"INBOX", "Jobs"} <= {f["name"] for f in body["folders"]}
    assert body["default_folders"] == ["INBOX"]
    assert db.query_one("SELECT 1 AS x FROM imap_mailboxes") is None


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"password": "wrong"}, 400, "IMAP_AUTH_FAILED"),
        ({"folders": ["INBOX", "Nope"]}, 400, "IMAP_FOLDER_MISSING"),
        ({"port": 1}, 502, "IMAP_UNREACHABLE"),
    ],
)
def test_a_mailbox_that_cannot_be_read_is_refused_with_its_reason(
    mailbox, client, admin_headers, change, status, code
):
    resp = client.post("/v1/user/imap", json=mailbox.credentials(**change), headers=admin_headers)
    assert resp.status_code == status, resp.text
    assert resp.json()["detail"]["code"] == code
    assert db.query_one("SELECT 1 AS x FROM imap_mailboxes") is None


def test_a_private_host_is_refused_without_connecting(client, admin_headers):
    """No fixture here: the real resolver and SSRF rules decide."""
    resp = client.post(
        "/v1/user/imap",
        json={
            "host": "127.0.0.1",
            "port": 993,
            "security": "tls",
            "username": "me",
            "password": "pw",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "IMAP_HOST_REFUSED"


def test_plaintext_is_not_a_mode(mailbox, client, admin_headers):
    resp = client.post(
        "/v1/user/imap", json=mailbox.credentials() | {"security": "none"}, headers=admin_headers
    )
    assert resp.status_code == 422


# --- syncing ---------------------------------------------------------------


def test_a_sync_stores_the_mailbox_and_then_only_what_is_new(mailbox, client, admin_headers):
    mailbox.deliver("INBOX", message(1), message(2), message(3))
    _connect(client, admin_headers, mailbox)
    assert imap_sync.sync_mailbox(0, _admin()) == 3
    stored = _messages(_admin())
    assert [m["source"] for m in stored] == ["imap"] * 3
    assert _status(client, admin_headers)["state"] == "ok"

    mailbox.deliver("INBOX", message(4))
    assert imap_sync.sync_mailbox(0, _admin()) == 1
    assert len(_messages(_admin())) == 4
    assert imap_sync.sync_mailbox(0, _admin()) == 0


def test_mail_already_imported_from_another_source_is_not_read_again(
    mailbox, client, admin_headers
):
    """Dedupe is by Message-ID, the key every importer stores, so a message
    that arrived through Gmail or an archive is one row whatever reads it."""
    mail_store.store_messages(
        _admin(),
        [
            ImportedMessage(
                provider_message_id="<imap-test-1@example.test>",
                source="gmail",
                subject="from gmail",
            )
        ],
    )
    mailbox.deliver("INBOX", message(1), message(2))
    _connect(client, admin_headers, mailbox)
    assert imap_sync.sync_mailbox(0, _admin()) == 1
    by_id = {m["provider_message_id"]: m for m in _messages(_admin())}
    assert by_id["<imap-test-1@example.test>"]["source"] == "gmail"
    assert by_id["<imap-test-1@example.test>"]["subject"] == "from gmail"
    assert by_id["<imap-test-2@example.test>"]["source"] == "imap"


def test_a_message_without_a_message_id_is_one_row_however_often_it_is_read(
    mailbox, client, admin_headers
):
    mailbox.create("Jobs")
    raw = message(9, message_id=None)
    mailbox.deliver("INBOX", raw)
    mailbox.deliver("Jobs", raw)
    _connect(client, admin_headers, mailbox, folders=["INBOX", "Jobs"])
    imap_sync.sync_mailbox(0, _admin())
    imap_sync.sync_mailbox(0, _admin())
    stored = _messages(_admin())
    assert len(stored) == 1
    assert stored[0]["provider_message_id"].startswith("imap-sha256-")


def test_the_newest_mail_comes_first_and_the_sweep_backfills_the_rest(
    mailbox, client, admin_headers
):
    write_config("mail_sync_per_cycle", 2)
    write_config("mail_reconciliation_messages_per_cycle", 2)
    mailbox.deliver("INBOX", *(message(n) for n in range(1, 8)))
    _connect(client, admin_headers, mailbox)

    imap_sync.sync_mailbox(0, _admin())
    ids = {m["provider_message_id"] for m in _messages(_admin())}
    # The newest two as new mail, the two below them by the sweep.
    assert ids == {f"<imap-test-{n}@example.test>" for n in (4, 5, 6, 7)}
    assert _status(client, admin_headers)["state"] == "backfilling"

    imap_sync.sync_mailbox(0, _admin())
    imap_sync.sync_mailbox(0, _admin())
    assert len(_messages(_admin())) == 7
    status = _status(client, admin_headers)
    assert status["state"] == "ok"
    assert status["folders"][0]["sweep_completed_at"] is not None


def test_a_completed_sweep_starts_again_and_finds_what_new_mail_could_not(
    mailbox, client, admin_headers
):
    """A message stored by neither read (here, deleted from the database)
    is found by the next sweep, as Gmail's reconciliation finds mail added
    to an earlier range."""
    mailbox.deliver("INBOX", message(1), message(2))
    _connect(client, admin_headers, mailbox)
    imap_sync.sync_mailbox(0, _admin())
    db.execute(
        "DELETE FROM email_messages WHERE provider_message_id = '<imap-test-1@example.test>'"
    )
    imap_sync.sync_mailbox(0, _admin())
    assert len(_messages(_admin())) == 2


def test_a_changed_uidvalidity_reads_the_folder_again_and_says_so(mailbox, client, admin_headers):
    mailbox.create("Jobs")
    mailbox.deliver("Jobs", message(1), message(2), message(3))
    _connect(client, admin_headers, mailbox, folders=["Jobs"])
    imap_sync.sync_mailbox(0, _admin())
    before = mailbox.uidvalidity("Jobs")

    # Recreated on the server: new UIDVALIDITY, UIDs from 1 again, the same
    # mail and one more.
    mailbox.delete("Jobs")
    mailbox.create("Jobs")
    mailbox.deliver("Jobs", message(1), message(2), message(3), message(4))
    assert mailbox.uidvalidity("Jobs") != before
    write_config("mail_sync_per_cycle", 1)
    write_config("mail_reconciliation_messages_per_cycle", 1)

    imap_sync.sync_mailbox(0, _admin())
    status = _status(client, admin_headers)
    assert status["state"] == "resyncing"
    assert status["folders"][0]["state"] == "resyncing"
    assert status["folders"][0]["uidvalidity_changed_at"] is not None
    cursor = db.query_one("SELECT uidvalidity FROM imap_folder_cursors WHERE folder = 'Jobs'")
    assert cursor["uidvalidity"] == mailbox.uidvalidity("Jobs")

    for _ in range(4):
        imap_sync.sync_mailbox(0, _admin())
    assert len(_messages(_admin())) == 4
    assert _status(client, admin_headers)["state"] == "ok"


# --- failures the person sees ---------------------------------------------


def test_a_refused_password_stops_syncing_until_the_person_connects_again(
    mailbox, client, admin_headers
):
    _connect(client, admin_headers, mailbox)
    db.execute(
        "UPDATE imap_mailboxes SET password_enc = %s WHERE user_id = %s",
        (crypto.encrypt("changed-on-the-server"), _admin()),
    )
    imap_sync.sync_mailbox(0, _admin())
    status = _status(client, admin_headers)
    assert status["state"] == "auth_failed"
    assert status["error"]
    assert _admin() not in imap_accounts.syncable_user_ids()
    failed_at = db.query_one("SELECT auth_failed_at FROM imap_mailboxes")["auth_failed_at"]
    imap_sync.sync_mailbox(0, _admin())
    assert db.query_one("SELECT auth_failed_at FROM imap_mailboxes")["auth_failed_at"] == failed_at

    _connect(client, admin_headers, mailbox)
    assert _status(client, admin_headers)["state"] == "pending"
    assert _admin() in imap_accounts.syncable_user_ids()


def test_an_unreachable_server_is_shown_until_a_sync_finishes(mailbox, client, admin_headers):
    _connect(client, admin_headers, mailbox)
    db.execute("UPDATE imap_mailboxes SET port = 1 WHERE user_id = %s", (_admin(),))
    imap_sync.sync_mailbox(0, _admin())
    status = _status(client, admin_headers)
    assert status["state"] == "unreachable"
    assert status["error"]
    assert _admin() in imap_accounts.syncable_user_ids()

    db.execute(
        "UPDATE imap_mailboxes SET port = %s WHERE user_id = %s",
        (mailbox.server().port, _admin()),
    )
    imap_sync.sync_mailbox(0, _admin())
    assert _status(client, admin_headers)["state"] == "ok"


def test_a_folder_gone_from_the_server_is_shown_and_the_rest_still_sync(
    mailbox, client, admin_headers
):
    mailbox.create("Jobs")
    _connect(client, admin_headers, mailbox, folders=["INBOX", "Jobs"])
    mailbox.delete("Jobs")
    mailbox.deliver("INBOX", message(1))
    imap_sync.sync_mailbox(0, _admin())
    status = _status(client, admin_headers)
    assert status["state"] == "folder_failed"
    jobs = next(f for f in status["folders"] if f["name"] == "Jobs")
    assert jobs["state"] == "folder_failed"
    assert jobs["error"]
    assert len(_messages(_admin())) == 1


def _uids_in(uid_set: str) -> set[int]:
    out: set[int] = set()
    for part in uid_set.split(","):
        low, _, high = part.partition(":")
        out.update(range(int(low), int(high or low) + 1))
    return out


def test_a_message_the_server_will_not_fetch_is_skipped_and_the_rest_sync(
    mailbox, client, admin_headers, monkeypatch
):
    """Gmail answers NO, "Some messages could not be FETCHed", for a damaged
    message, and leaves the others' answers queued as it does so. That
    message alone is skipped: the folder's position moves past it and the
    folders after it still sync."""
    mailbox.create("Jobs")
    mailbox.deliver("INBOX", message(1), message(2), message(3))
    mailbox.deliver("Jobs", message(10))
    _connect(client, admin_headers, mailbox, folders=["INBOX", "Jobs"])
    damaged = 2  # INBOX's second message; Jobs holds no UID 2
    real_call = imap.Session._call

    def call(self, *args, uid=False):
        typ, data = real_call(self, *args, uid=uid)
        if not (uid and args[0] == "FETCH" and damaged in _uids_in(args[1])):
            return typ, data
        kept = [
            item
            for line, literal in imap._fetched(data)
            if f"UID {damaged} " not in line.decode() + " "
            for item in ((line, literal), b")")
        ]
        self._conn.untagged_responses["FETCH"] = kept
        return "NO", [b"Some messages could not be FETCHed (Failure)"]

    monkeypatch.setattr(imap.Session, "_call", call)
    assert imap_sync.sync_mailbox(0, _admin()) == 3
    ids = {m["provider_message_id"] for m in _messages(_admin())}
    assert ids == {f"<imap-test-{n}@example.test>" for n in (1, 3, 10)}
    assert _status(client, admin_headers)["state"] == "ok"
    inbox = db.query_one(
        "SELECT high_uid FROM imap_folder_cursors WHERE user_id = %s AND folder = 'INBOX'",
        (_admin(),),
    )
    assert inbox["high_uid"] == 3


def test_a_failure_recorded_by_a_sync_of_the_old_credentials_does_not_mark_new_ones(
    mailbox, client, admin_headers
):
    _connect(client, admin_headers, mailbox)
    stale = imap_accounts.load(_admin())
    _connect(client, admin_headers, mailbox)
    imap_accounts.record_auth_failure(stale, "refused")
    assert _status(client, admin_headers)["state"] == "pending"


# --- reconnecting, disconnecting, and other people -------------------------


def test_reconnecting_as_another_account_forgets_the_old_positions(mailbox, client, admin_headers):
    mailbox.deliver("INBOX", message(1))
    _connect(client, admin_headers, mailbox)
    imap_sync.sync_mailbox(0, _admin())
    assert db.query_one("SELECT count(*) AS n FROM imap_folder_cursors")["n"] == 1
    _connect(client, admin_headers, mailbox)
    assert db.query_one("SELECT count(*) AS n FROM imap_folder_cursors")["n"] == 1
    mailbox.username = mailbox.username + "b"
    _connect(client, admin_headers, mailbox)
    assert db.query_one("SELECT count(*) AS n FROM imap_folder_cursors")["n"] == 0


def test_disconnect_forgets_the_mailbox_and_keeps_the_mail(mailbox, client, admin_headers):
    mailbox.deliver("INBOX", message(1))
    _connect(client, admin_headers, mailbox)
    imap_sync.sync_mailbox(0, _admin())
    assert client.delete("/v1/user/imap", headers=admin_headers).json() == {"ok": True}
    assert db.query_one("SELECT 1 AS x FROM imap_mailboxes") is None
    assert db.query_one("SELECT 1 AS x FROM imap_folder_cursors") is None
    assert len(_messages(_admin())) == 1
    assert _status(client, admin_headers)["state"] == "not_connected"
    assert client.delete("/v1/user/imap", headers=admin_headers).json() == {"ok": False}


def test_another_person_sees_and_removes_nothing(
    mailbox, client, admin_headers, other_user_headers
):
    _connect(client, admin_headers, mailbox)
    assert _status(client, other_user_headers)["connected"] is False
    assert client.delete("/v1/user/imap", headers=other_user_headers).json() == {"ok": False}
    assert db.query_one("SELECT 1 AS x FROM imap_mailboxes") is not None


def test_a_sync_of_replaced_credentials_writes_no_positions(mailbox, client, admin_headers):
    mailbox.deliver("INBOX", message(1))
    _connect(client, admin_headers, mailbox)
    stale = imap_accounts.load(_admin())
    _connect(client, admin_headers, mailbox)
    with imap.session(mailbox.server(), mailbox.username, mailbox.password) as session:
        imap_sync._sync_folder(session, stale, "INBOX", recent=10, sweep=10)
    assert db.query_one("SELECT 1 AS x FROM imap_folder_cursors") is None


@pytest.mark.asyncio
async def test_one_mailbox_failing_does_not_stop_the_others(monkeypatch):
    attempted: list[int] = []

    def sync(task_id, user_id):
        attempted.append(user_id)
        if user_id == 1:
            raise RuntimeError("unforeseen")
        return 0

    monkeypatch.setattr(imap_accounts, "syncable_user_ids", lambda: [1, 2])
    monkeypatch.setattr(imap_sync, "sync_mailbox", sync)
    with pytest.raises(RuntimeError):
        await imap_sync.handle_sync_imap(0, {})
    assert attempted == [1, 2]


def test_a_folder_name_that_could_end_the_command_is_refused(mailbox, client, admin_headers):
    resp = client.post(
        "/v1/user/imap",
        json=mailbox.credentials(folders=['INBOX"\r\nX1 DELETE Archive\r\nX2 EXAMINE "INBOX']),
        headers=admin_headers,
    )
    assert resp.status_code == 422
