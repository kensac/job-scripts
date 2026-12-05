"""Moving every payload between a directory and a bucket (api.payload_moves)."""

from __future__ import annotations

from dataclasses import asdict

import pytest

from api import db, payload_moves
from core.payloads import stores
from core.payloads.backends import FilesystemObjects
from core.payloads.objects import PayloadRef, PayloadStore, payload_digest, put_values
from core.payloads.stores import WrongStore
from tests.payload_store_support import MemoryObjects


@pytest.fixture
def directory(monkeypatch, tmp_path) -> PayloadStore:
    monkeypatch.setenv("JOBTRACKER_DATA_DIR", str(tmp_path / "data"))
    stores.claim()
    return PayloadStore(FilesystemObjects(tmp_path / "data"))


def test_a_copy_resumes_where_it_stopped(directory):
    first = directory.put_verified({"a": 1})
    directory.put_bundle({"page": "text"})
    bucket = MemoryObjects("fleet")
    bucket.stored[first.key] = directory.objects.read(first.key, first.size)
    assert payload_moves.copy(directory.objects, bucket)["copied"] == 1
    assert payload_moves.copy(directory.objects, bucket)["copied"] == 0
    assert sorted(bucket.inventory()) == sorted(directory.objects.inventory())


def test_bytes_that_do_not_match_their_key_are_not_copied(directory, tmp_path):
    ref = directory.put_verified([1])
    (tmp_path / "data" / ref.key).write_bytes(b"[2]")
    bucket = MemoryObjects("fleet")
    with pytest.raises(payload_moves.CopyFailed, match="1 objects did not copy"):
        payload_moves.copy(directory.objects, bucket)
    assert bucket.stored == {}


def test_after_a_move_old_references_are_read_from_the_new_store(directory):
    ref = directory.put_verified({"jobs": [1]})
    member = payload_digest("member")
    links = put_values({member: "member"}, directory)
    bucket = PayloadStore(MemoryObjects("fleet"))
    payload_moves.move(directory.objects, bucket.objects, finish=True)
    stores.forget_moves()
    assert bucket.get(PayloadRef.parse(asdict(ref))) == {"jobs": [1]}
    sha, size = links[member]
    assert bucket.get_digest_member(sha.hex(), size, member, {}) == "member"
    with pytest.raises(WrongStore, match="moved into fleet"):
        stores.claim()


def test_a_store_never_moved_in_is_still_refused(directory):
    ref = directory.put_verified([1])
    other = PayloadStore(MemoryObjects("elsewhere"))
    other.objects.put(ref.key, directory.objects.read(ref.key, ref.size), "application/json")
    with pytest.raises(Exception, match="different bucket"):
        other.get(ref)


def test_finishing_waits_for_the_workers_to_stop(directory):
    db.execute("INSERT INTO worker_status (name, last_seen) VALUES ('w1', now())")
    with pytest.raises(payload_moves.CopyFailed, match="w1"):
        payload_moves.move(directory.objects, MemoryObjects("fleet"), finish=True)
    assert (
        db.query_one("SELECT count(*) AS n FROM payload_stores WHERE moved_to IS NOT NULL")["n"]
        == 0
    )


def test_moving_back_makes_the_directory_current_again(directory):
    ref = directory.put_verified([1])
    bucket = MemoryObjects("fleet")
    payload_moves.move(directory.objects, bucket, finish=True)
    written_on_s3 = PayloadStore(bucket).put_verified([2])
    payload_moves.move(bucket, directory.objects, finish=True)
    stores.forget_moves()
    assert stores.claim() is not None
    assert directory.get(PayloadRef.parse(asdict(written_on_s3))) == [2]
    assert directory.get(ref) == [1]
