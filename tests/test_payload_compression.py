"""Payload objects stored compressed (core.payloads.objects, stored_form), and
the run that rewrites objects stored as plain JSON (core.payloads.compression)."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import threading
from compression import zstd
from dataclasses import asdict, replace

import pytest

from api import db
from api.config import CONFIG_KEYS
from api.payload_moves import copy
from api.worker_lifecycle import scheduling
from core import page_fetches
from core.payloads import compression
from core.payloads.backends import FilesystemObjects
from core.payloads.collection import _REFERENCED_SIZES, REFERENCES, collect
from core.payloads.compression import compress
from core.payloads.objects import (
    ZSTD_FRAME,
    PayloadRef,
    PayloadStore,
    PayloadUnavailable,
    claim,
    encode_payload,
    payload_digest,
    put_values,
)
from tasks import payload_compression
from tests.factories.jobs import make_fetch
from tests.factories.tasks import make_task
from tests.payload_store_support import memory
from tests.payload_store_support import objects as objects

# Text that compresses, as the payloads stored do.
JOBS = [
    {"url": f"https://boards.example.test/acme/jobs/{n}", "company": "Acme", "title": "Engineer"}
    for n in range(200)
]
TEXT = "A posting's page. Responsibilities: build and run the service. " * 40


def _job_list_task(store: PayloadStore, jobs: list) -> str:
    ref = store.put_verified(jobs)
    db.execute(
        "INSERT INTO tasks (kind, payload) VALUES ('run_filter_batch_chunk', %s)",
        (db.jsonb({"jobs_ref": asdict(ref), "candidate_count": len(jobs)}),),
    )
    return ref.key


def _batch_object(store: PayloadStore, *values) -> str:
    links = put_values({payload_digest(v): v for v in values}, store)
    digest, size = next(iter(links.values()))
    key = f"payloads/v3/sha256/{digest.hex()}.json"
    db.execute(
        "INSERT INTO batch_objects (bucket, key, sha256, size, version) VALUES (%s, %s, %s, %s, 3)",
        (store.bucket, key, digest.hex(), size),
    )
    return key


def _stored(store: PayloadStore, key: str) -> bytes:
    return memory(store).stored[key]


# Writing and reading


def test_the_mode_defaults_to_off_in_the_registry_and_in_the_upload_sql():
    assert CONFIG_KEYS["payload_compression_mode"].default == "off"
    db.execute("DELETE FROM app_config WHERE key = 'payload_compression_mode'")
    assert claim(["payloads/v2/sha256/" + "a" * 64 + ".json"]) is False


def test_a_compressed_object_has_the_reference_its_json_would(objects, set_config):
    store = objects
    plain = store.put_verified(JOBS)
    raw = encode_payload(JOBS)
    assert _stored(store, plain.key) == raw
    memory(store).stored.clear()

    set_config("payload_compression_mode", "write")
    packed = store.put_verified(JOBS)
    # Content addressing is unchanged: the same key, digest and size, all of
    # the canonical JSON, so a dedupe across the change finds the object.
    assert packed == plain
    assert packed.sha256 == hashlib.sha256(raw).hexdigest() and packed.size == len(raw)
    stored = _stored(store, packed.key)
    assert stored.startswith(ZSTD_FRAME) and len(stored) < len(raw) / 5
    assert zstd.decompress(stored) == raw
    assert store.get(packed) == JOBS


def test_a_bundle_and_its_members_read_the_same_compressed(objects, set_config):
    store = objects
    set_config("payload_compression_mode", "write")
    refs = store.put_bundle({"a": TEXT, "b": JOBS})
    assert _stored(store, refs["a"].key).startswith(ZSTD_FRAME)
    assert store.get_member(refs["a"]) == TEXT and store.get_member(refs["b"]) == JOBS
    links = put_values({payload_digest(TEXT): TEXT}, store)
    digest, size = links[payload_digest(TEXT)]
    assert store.get_digest_member(digest.hex(), size, payload_digest(TEXT), {}) == TEXT


def test_objects_of_both_forms_are_read_side_by_side(objects, set_config):
    store = objects
    old = store.put_verified(JOBS)
    set_config("payload_compression_mode", "write")
    new = store.put_verified([TEXT])
    assert not _stored(store, old.key).startswith(ZSTD_FRAME)
    assert _stored(store, new.key).startswith(ZSTD_FRAME)
    assert store.get(old) == JOBS and store.get(new) == [TEXT]
    # Turning it off changes nothing written; new objects are plain again.
    set_config("payload_compression_mode", "off")
    assert store.get(new) == [TEXT]
    assert not _stored(store, store.put_verified(["x" * 300]).key).startswith(ZSTD_FRAME)


def test_a_value_compression_would_not_shrink_is_stored_as_json(objects, set_config):
    store = objects
    set_config("payload_compression_mode", "write")
    ref = store.put_verified(["q"])
    assert _stored(store, ref.key) == b'["q"]'
    assert store.get(ref) == ["q"]


@pytest.mark.parametrize("damage", ["flipped", "truncated", "trailing", "larger", "bomb"])
def test_a_damaged_compressed_object_is_refused(objects, set_config, damage):
    store = objects
    set_config("payload_compression_mode", "write")
    ref = store.put_verified(JOBS)
    stored = bytearray(_stored(store, ref.key))
    if damage == "flipped":
        stored[len(stored) // 2] ^= 0xFF
    elif damage == "truncated":
        del stored[-8:]
    elif damage == "trailing":
        stored += b"{}"
    elif damage == "larger":
        # Another value's frame, decoding to more than the reference sizes.
        stored = bytearray(zstd.compress(encode_payload(JOBS + JOBS)))
    else:
        # A small frame that decodes to far more than the reference allows.
        stored = bytearray(zstd.compress(b"[" + b"0," * 10_000_000 + b"0]"))
    memory(store).stored[ref.key] = bytes(stored)
    with pytest.raises(PayloadUnavailable, match=r"integrity|unavailable"):
        store.get(ref)
    with pytest.raises(PayloadUnavailable):
        store.get(replace(ref, size=ref.size + 1))


# The migration


def test_referenced_objects_are_compressed_in_place_and_read_the_same(objects):
    store = objects
    job_list = _job_list_task(store, JOBS)
    bundle = _batch_object(store, TEXT, [TEXT, 1])
    fetch = make_fetch("https://a.test/1", content=TEXT * 2)
    unreferenced = store.put_verified([TEXT, "nobody names this"]).key
    before = dict(memory(store).stored)

    summary = compress(store)
    raw = memory(store).stored
    assert summary.rewritten.objects == 3 and summary.finished
    assert summary.unreferenced.objects == 1 and raw[unreferenced] == before[unreferenced]
    assert set(raw) == set(before)
    for key in (job_list, bundle):
        assert raw[key].startswith(ZSTD_FRAME)
        assert zstd.decompress(raw[key]) == before[key]
    assert summary.stored_after == sum(len(raw[k]) for k in raw if raw[k].startswith(ZSTD_FRAME))
    # Every reader reads what it read before.
    [task] = db.query("SELECT payload FROM tasks WHERE payload ? 'jobs_ref'")
    assert store.get(PayloadRef.parse(task["payload"]["jobs_ref"])) == JOBS
    assert page_fetches.text_of(fetch) == TEXT * 2

    # A run with nothing left reads no object.
    memory(store).gets.clear()
    again = compress(store)
    assert (again.rewritten.objects, again.already.objects, again.finished) == (0, 3, True)
    assert memory(store).gets == []


def test_a_bounded_run_leaves_the_rest_for_the_next(objects):
    store = objects
    keys = [_job_list_task(store, [*JOBS, {"n": n}]) for n in range(4)]
    first = compress(store, max_objects=2)
    assert first.rewritten.objects == 2 and first.remaining.objects == 2
    assert not first.finished
    second = compress(store, max_objects=2)
    assert second.rewritten.objects == 2 and second.already.objects == 2 and second.finished
    assert all(_stored(store, key).startswith(ZSTD_FRAME) for key in keys)


def test_a_run_stopped_between_pages_is_resumed(objects):
    store = objects
    for n in range(6):
        _job_list_task(store, [*JOBS, {"n": n}])
    pages = iter([False, True])
    stopped = compress(store, stop=lambda: next(pages, True))
    # Pages of two (MemoryObjects): one page rewritten, then stopped.
    assert stopped.rewritten.objects == 2 and not stopped.finished
    resumed = compress(store)
    assert (resumed.rewritten.objects, resumed.already.objects) == (4, 2)
    assert resumed.finished


def test_an_object_that_does_not_match_its_rows_is_left_as_it_is(objects):
    store = objects
    key = _job_list_task(store, JOBS)
    memory(store).stored[key] = b"[" + encode_payload(JOBS)[1:-1].replace(b"Acme", b"Acmf") + b"]"
    summary = compress(store)
    assert summary.mismatched == 1 and summary.rewritten.objects == 0
    assert not _stored(store, key).startswith(ZSTD_FRAME)


def test_a_failed_put_leaves_the_json_and_is_retried(objects):
    store = objects
    key = _job_list_task(store, JOBS)
    memory(store).fail_put = True
    summary = compress(store)
    assert summary.failed == 1 and not summary.finished
    assert _stored(store, key) == encode_payload(JOBS)
    memory(store).fail_put = False
    assert compress(store).rewritten.objects == 1


def test_a_read_back_that_differs_puts_the_json_back(objects):
    store = objects
    key = _job_list_task(store, JOBS)
    raw = encode_payload(JOBS)
    fake = memory(store)
    real_put = fake.put

    def corrupting_put(key: str, raw: bytes, content_type: str) -> None:
        real_put(key, raw[:-4] if raw.startswith(ZSTD_FRAME) else raw, content_type)

    fake.put = corrupting_put
    summary = compress(store)
    assert summary.failed == 1
    assert _stored(store, key) == raw


# Concurrency with writers and the collector


def test_a_writer_storing_the_same_object_meanwhile_loses_nothing(objects, set_config):
    store = objects
    ref = store.put_verified(JOBS)
    key = _job_list_task(store, JOBS)
    fake = memory(store)
    real_read = fake.read
    raced = threading.Event()

    def read_then_write(key: str, limit: int) -> bytes:
        data = real_read(key, limit)
        if not raced.is_set():
            raced.set()
            # A writer uploads the same digest as plain JSON between the
            # run's read and its put.
            store.put_verified(JOBS)
        return data

    fake.read = read_then_write
    assert compress(store).rewritten.objects == 1
    fake.read = real_read
    assert store.get(ref) == JOBS
    # And the other order: a compressing writer after the run's put.
    set_config("payload_compression_mode", "write")
    store.put_verified(JOBS)
    assert store.get(ref) == JOBS and _stored(store, key).startswith(ZSTD_FRAME)


def test_writers_and_a_run_at_once_leave_every_object_readable(objects, set_config):
    store = objects
    values = [[*JOBS, {"n": n}] for n in range(12)]
    refs = [store.put_verified(v) for v in values]
    for ref in refs:
        db.execute(
            "INSERT INTO tasks (kind, payload) VALUES ('run_filter_batch_chunk', %s)",
            (db.jsonb({"jobs_ref": asdict(ref), "candidate_count": 1}),),
        )
    set_config("payload_compression_mode", "write")
    errors: list[BaseException] = []

    def writer(offset: int) -> None:
        try:
            for value in values[offset:] + values[:offset]:
                store.put_verified(value)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    compress(store)
    for thread in threads:
        thread.join()
    assert errors == []
    assert [store.get(ref) for ref in refs] == values
    assert compress(store).finished


def test_an_object_the_collector_is_deleting_is_not_rewritten(objects):
    store = objects
    key = _job_list_task(store, JOBS)
    db.execute(
        "INSERT INTO payload_collection_marks (key, size, last_modified, deleting_since) "
        "VALUES (%s, 1, now(), now())",
        (key,),
    )
    summary = compress(store)
    assert summary.collecting == 1 and summary.rewritten.objects == 0
    assert _stored(store, key) == encode_payload(JOBS)


def test_rewriting_a_marked_object_takes_its_mark_and_the_sweep_keeps_it(objects):
    store = objects
    key = _job_list_task(store, JOBS)
    db.execute(
        "INSERT INTO payload_collection_marks (key, size, last_modified, armed_xmax) "
        "VALUES (%s, 1, now() - interval '9 days', 1)",
        (key,),
    )
    assert compress(store).rewritten.objects == 1
    assert db.query("SELECT 1 FROM payload_collection_marks") == []
    collect(
        store.objects,
        grace=datetime.timedelta(days=7),
        settle=datetime.timedelta(0),
        dry_run=False,
    )
    assert key in memory(store).stored


def test_the_collector_deletes_an_unreferenced_compressed_object(objects, set_config):
    store = objects
    set_config("payload_compression_mode", "write")
    kept = _job_list_task(store, JOBS)
    dropped = store.put_verified([TEXT]).key
    assert _stored(store, dropped).startswith(ZSTD_FRAME)
    for key in memory(store).written:
        memory(store).written[key] -= datetime.timedelta(days=8)
    for _ in range(2):
        collect(
            store.objects,
            grace=datetime.timedelta(days=7),
            settle=datetime.timedelta(0),
            dry_run=False,
        )
    assert dropped not in memory(store).stored and kept in memory(store).stored


# Moves, scheduling and the task


def test_a_move_copies_a_compressed_object_and_checks_its_digest(objects, set_config, tmp_path):
    store = objects
    set_config("payload_compression_mode", "write")
    ref = store.put_verified(JOBS)
    target = FilesystemObjects(tmp_path / "target")
    assert copy(store.objects, target)["copied"] == 1
    assert target.read(ref.key, ref.size + 1) == _stored(store, ref.key)
    assert PayloadStore(target).get(replace(ref, bucket=target.bucket)) == JOBS

    memory(store).stored[ref.key] = zstd.compress(encode_payload(JOBS + JOBS))
    with pytest.raises(Exception, match="digest"):
        copy(store.objects, FilesystemObjects(tmp_path / "second"))


def test_compression_runs_each_cycle_while_migrating_until_none_is_left(set_config):
    scheduling._schedule_storage_upkeep("2026-12-09T04:00")
    assert db.query("SELECT 1 FROM tasks WHERE kind = 'compress_payloads'") == []
    set_config("payload_compression_mode", "write")
    scheduling._schedule_storage_upkeep("2026-12-09T05:00")
    assert db.query("SELECT 1 FROM tasks WHERE kind = 'compress_payloads'") == []

    set_config("payload_compression_mode", "migrate")
    scheduling._schedule_storage_upkeep("2026-12-09T06:00")
    scheduling._schedule_storage_upkeep("2026-12-09T07:00")
    rows = db.query("SELECT dedupe_key FROM tasks WHERE kind = 'compress_payloads'")
    # One at a time: the second cycle found the first still queued.
    assert [r["dedupe_key"] for r in rows] == ["compress-payloads:2026-12-09T06:00"]

    db.execute(
        "UPDATE tasks SET status = 'done', finished_at = now(), progress = %s "
        "WHERE kind = 'compress_payloads'",
        (db.jsonb({"finished": False}),),
    )
    scheduling._schedule_storage_upkeep("2026-12-09T08:00")
    db.execute(
        "UPDATE tasks SET status = 'done', finished_at = now(), progress = %s "
        "WHERE kind = 'compress_payloads'",
        (db.jsonb({"finished": True}),),
    )
    scheduling._schedule_storage_upkeep("2026-12-09T09:00")
    rows = db.query("SELECT dedupe_key FROM tasks WHERE kind = 'compress_payloads' ORDER BY id")
    assert [r["dedupe_key"] for r in rows] == [
        "compress-payloads:2026-12-09T06:00",
        "compress-payloads:2026-12-09T08:00",
    ]


def test_the_task_compresses_only_while_migrating(set_config, objects):
    store = objects
    key = _job_list_task(store, JOBS)
    task = make_task(payload_compression.KIND, status="running")
    set_config("payload_compression_mode", "write")
    asyncio.run(payload_compression.handle_compress_payloads(task, {}))
    assert _stored(store, key) == encode_payload(JOBS)

    set_config("payload_compression_mode", "migrate")
    asyncio.run(payload_compression.handle_compress_payloads(task, {}))
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task,))["progress"]
    assert progress["rewritten"]["objects"] == 1 and progress["finished"] is True
    assert (progress["done"], progress["total"]) == (1, 1)
    assert "none left" in progress["label"]
    assert _stored(store, key).startswith(ZSTD_FRAME)


def test_the_run_reads_the_references_the_collector_keeps():
    # One list for both: an object the collector keeps is one this rewrites.
    assert compression.referenced_sizes.__module__ == "core.payloads.collection"
    for reference in REFERENCES:
        assert reference.digest in _REFERENCED_SIZES and reference.size in _REFERENCED_SIZES
