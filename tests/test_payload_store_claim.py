"""A process refuses to start on a payload store that is not the one the
instance keeps its payloads in (core.payloads.stores)."""

from __future__ import annotations

import pytest

from api import db
from core.payloads import stores
from core.payloads.stores import Recorded, WrongStore
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.payload_store_support import MemoryObjects


def _names():
    return [r["name"] for r in db.query("SELECT name FROM payload_stores ORDER BY first_used_at")]


def test_every_process_on_the_same_directory_starts(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "data"))
    first = stores.claim()
    second = stores.claim()
    assert first is not None and second is not None
    assert first.bucket == second.bucket
    assert _names() == [first.bucket]
    assert db.query_one("SELECT kind FROM payload_stores")["kind"] == "filesystem"


def test_a_second_directory_is_refused_and_not_recorded(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "host-a"))
    first = stores.claim()
    assert first is not None
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "host-b"))
    with pytest.raises(WrongStore, match="seen by one host only"):
        stores.claim()
    assert _names() == [first.bucket]


def test_a_bucket_is_refused_while_a_directory_holds_the_payloads(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "data"))
    directory = stores.claim()
    assert directory is not None
    reason = stores.refusal(MemoryObjects("fleet"), stores.recorded())
    assert reason is not None and directory.bucket in reason


def test_a_moved_store_is_refused_with_where_it_went(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "data"))
    directory = stores.claim()
    assert directory is not None
    db.execute("INSERT INTO payload_stores (name, kind, location) VALUES ('fleet', 's3', 'bucket')")
    db.execute(
        "UPDATE payload_stores SET moved_to = 'fleet', moved_at = now() WHERE name = %s",
        (directory.bucket,),
    )
    with pytest.raises(WrongStore, match="moved into fleet"):
        stores.claim()


def test_buckets_are_not_compared_with_each_other():
    """A fleet on S3 never had this check; a second bucket name must not stop
    it starting."""
    assert stores.refusal(MemoryObjects("b"), [Recorded("a", "s3", "bucket a", None)]) is None


def test_no_store_is_no_claim(monkeypatch):
    monkeypatch.delenv("JOBTRACKER_DATA_DIR")
    assert stores.claim() is None
    assert _names() == []


def test_an_admin_reads_which_store_the_instance_uses(client, admin_headers, user_headers):
    stores.claim()
    response = client.get("/v1/admin/storage", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "filesystem"
    assert body["shared"] is False
    assert body["problem"] is None
    assert [r["name"] for r in body["recorded"]] == [body["name"]]
    assert client.get("/v1/admin/storage", headers=user_headers).status_code == 403


def test_a_half_configured_bucket_is_reported_not_raised(client, admin_headers, monkeypatch):
    monkeypatch.setenv("JOBTRACKER_S3_BUCKET", "payloads")
    body = client.get("/v1/admin/storage", headers=admin_headers).json()
    assert body["kind"] == "s3"
    assert body["shared"] is True
    assert "are required" in body["problem"]
