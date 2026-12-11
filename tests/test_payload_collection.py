"""Collecting payload objects no row references (core.payloads.collection),
and the claims that keep an object a writer is about to reference."""

from __future__ import annotations

import datetime
import os
import threading

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from api import db
from api.worker_lifecycle import scheduling
from core import page_fetches
from core.catalog.listings import title_pattern_id
from core.payloads import collection, listings
from core.payloads.backends import FilesystemObjects
from core.payloads.collection import REFERENCES, collect
from core.payloads.objects import (
    PayloadStore,
    PayloadUnavailable,
    claim,
    payload_digest,
    put_values,
)
from tasks import payload_collection
from tests.factories.jobs import make_fetch
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.payload_store_support import memory
from tests.payload_store_support import objects as objects

DAY = datetime.timedelta(days=1)
GRACE = datetime.timedelta(days=7)


def _run(store: PayloadStore, *, dry_run: bool = False, settle=datetime.timedelta(0)):
    return collect(store.objects, grace=GRACE, settle=settle, dry_run=dry_run)


def _age(store: PayloadStore, *keys: str, by: datetime.timedelta = 8 * DAY) -> None:
    written = memory(store).written
    for key in keys or list(written):
        written[key] -= by


def _marks() -> dict[str, dict]:
    return {r["key"]: r for r in db.query("SELECT * FROM payload_collection_marks")}


def _v2(digest: str) -> str:
    return f"payloads/v2/sha256/{digest}.json"


def _v3(digest: str) -> str:
    return f"payloads/v3/sha256/{digest}.json"


def _job_list_task(store: PayloadStore, jobs: list) -> str:
    ref = store.put_verified(jobs)
    db.execute(
        "INSERT INTO tasks (kind, payload) VALUES ('run_filter_batch_chunk', %s)",
        (
            db.jsonb(
                {
                    "jobs_ref": {
                        "bucket": ref.bucket,
                        "key": ref.key,
                        "sha256": ref.sha256,
                        "size": ref.size,
                        "version": 2,
                    },
                    "candidate_count": len(jobs),
                }
            ),
        ),
    )
    return ref.key


def _bundle(store: PayloadStore, *values) -> tuple[str, int]:
    links = put_values({payload_digest(v): v for v in values}, store)
    digest, size = next(iter(links.values()))
    return digest.hex(), size


def _listing_naming(digest: str, size: int, value: str, url: str = "https://a.test/1") -> None:
    """A stored listing whose description is `value`, held as a member of
    bundle `digest`, as a pull leaves it."""
    db.execute(
        "INSERT INTO listings (url, source, pattern_id, description, description_sha256, "
        "description_object, description_object_size) VALUES (%s, 'acme', %s, '', %s, %s, %s)",
        (
            url,
            title_pattern_id(".*"),
            bytes.fromhex(payload_digest(value)),
            bytes.fromhex(digest),
            size,
        ),
    )


def _reuse(value: str, url: str = "https://a.test/1") -> tuple[list, int]:
    """What a pull listing `url` with `value` again would write."""
    return listings.reference_columns([(url, value, {})])


def test_an_unreferenced_object_is_deleted_by_the_run_after_the_one_that_marked_it(objects):
    store = objects
    kept_list = _job_list_task(store, [{"url": "https://a.test/1"}])
    dropped_list = store.put_verified([{"url": "https://a.test/2"}]).key
    fetch_text = "a posting's page"
    make_fetch("https://a.test/1", content=fetch_text)
    dropped_bundle, _ = _bundle(store, "a replaced listing description")
    raw = memory(store).stored
    legacy = "payloads/v1/sha256/" + "a" * 64 + ".json.gz"
    raw[legacy] = b"gzip"
    resume_part = "uploads/v1/9b2c0a39-6f3e-4c56-9d8e-1f1d5b1b9c11/0/" + "b" * 64
    raw[resume_part] = b"%PDF"
    for key in (legacy, resume_part):
        memory(store).written[key] = datetime.datetime.now(datetime.UTC)
    _age(store)
    fresh = store.put_verified(["written a minute ago"]).key

    first = _run(store)
    assert set(_marks()) == {dropped_list, _v3(dropped_bundle), legacy}
    assert (first.marked.objects, first.deleted.objects, first.other) == (3, 0, 1)
    assert first.recent.objects == 1
    assert set(raw) >= {dropped_list, _v3(dropped_bundle), legacy}

    second = _run(store)
    assert second.deleted.objects == 3
    assert second.deleted.bytes == first.marked.bytes
    assert _marks() == {}
    assert dropped_list not in raw and _v3(dropped_bundle) not in raw and legacy not in raw
    # What a row names, what was written within the grace period, and a
    # resume's file part are all still there, and still read.
    assert {kept_list, fresh, resume_part} <= set(raw)
    assert db.query_one("SELECT 1 FROM page_fetches WHERE content_object IS NOT NULL")

    [fetch] = db.query("SELECT id FROM page_fetches")
    assert page_fetches.text_of(fetch["id"]) == fetch_text


def test_a_dry_run_writes_and_deletes_nothing(objects):
    store = objects
    dropped = store.put_verified(["unreferenced"]).key
    _age(store)
    summary = _run(store, dry_run=True)
    assert (summary.marked.objects, summary.unreferenced.objects) == (1, 1)
    assert _marks() == {}
    assert dropped in memory(store).stored and memory(store).deleted == []

    _run(store)
    later = _run(store, dry_run=True, settle=datetime.timedelta(0))
    # A dry run reports the marks a real run would now delete, and deletes none.
    assert later.deleted.objects == 1 and dropped in memory(store).stored
    assert set(_marks()) == {dropped}


def test_a_mark_younger_than_the_settle_period_waits(objects):
    store = objects
    dropped = store.put_verified(["unreferenced"]).key
    _age(store)
    _run(store)
    waiting = _run(store, settle=DAY)
    assert (waiting.deleted.objects, waiting.waiting.objects) == (0, 1)
    db.execute("UPDATE payload_collection_marks SET marked_at = marked_at - interval '25 hours'")
    assert _run(store, settle=DAY).deleted.objects == 1
    assert dropped not in memory(store).stored


def test_a_bundle_stays_while_any_of_its_members_is_referenced(objects):
    store = objects
    make_fetch("https://a.test/1", content="first page")
    digest, size = _bundle(store, "second page", "third page")
    db.execute(
        "UPDATE page_fetches SET content_object = %s, content_object_size = %s, "
        "content_sha256 = %s, content_chars = %s",
        (bytes.fromhex(digest), size, bytes.fromhex(payload_digest("third page")), 10),
    )
    _age(store)
    _run(store)
    _run(store)
    assert _v3(digest) in memory(store).stored and _marks() == {}


def test_uploading_a_marked_object_again_keeps_it(objects):
    """Content addressing: a writer that uploads a value already stored
    names the same object. Its upload claims the key, which removes the mark,
    so the run that would have deleted it leaves it for the row to come."""
    store = objects
    value = [{"url": "https://a.test/1"}]
    key = store.put_verified(value).key
    _age(store)
    _run(store)
    assert set(_marks()) == {key}
    assert store.put_verified(value).key == key
    assert _marks() == {}
    assert _run(store).deleted.objects == 0
    assert store.get(store.put_verified(value)) == value


def test_a_pull_reusing_a_stored_reference_claims_it(objects):
    """A pull that finds its value already held by the stored row names that
    bundle again without uploading it. It claims the key first, which
    removes a mark the collector made meanwhile."""
    store = objects
    make_source("acme")
    value = "a description the board still lists"
    digest, size = _bundle(store, value)
    _listing_naming(digest, size, value)
    db.execute(
        "INSERT INTO payload_collection_marks (key, size, last_modified) VALUES (%s, %s, now())",
        (_v3(digest), size),
    )
    written = memory(store).written[_v3(digest)]
    [columns], inline = _reuse(value)
    assert inline == 0 and columns[2] == bytes.fromhex(digest)
    assert memory(store).written[_v3(digest)] == written, "reused, not uploaded again"
    assert _marks() == {}


def test_a_pull_whose_reused_object_is_being_deleted_uploads_it_afresh(objects):
    store = objects
    make_source("acme")
    value = "a description whose bundle is being deleted"
    digest, size = _bundle(store, value)
    _listing_naming(digest, size, value)
    db.execute(
        "INSERT INTO payload_collection_marks (key, size, last_modified, deleting_since) "
        "VALUES (%s, %s, now(), now())",
        (_v3(digest), size),
    )
    # The state the race leaves: a stored row names a bundle the sweep has
    # already taken. The reused key is refused, so the pull uploads the
    # value again, in a bundle of this pull's own, and names that one.
    [columns], inline = _reuse(value)
    assert inline == 0 and columns[2] not in (None, bytes.fromhex(digest))
    new = columns[2].hex()
    assert store.get_digest_member(new, columns[3], payload_digest(value), {}) == value
    with pytest.raises(PayloadUnavailable, match="being collected"):
        claim([_v3(digest)])


def test_an_object_being_deleted_cannot_be_uploaded_until_its_delete_is_done(objects):
    store = objects
    value = ["about to go"]
    ref = store.put_verified(value)
    _age(store)
    _run(store)
    # The sweep's state between moving a batch to deleting and its deletes.
    db.execute("UPDATE payload_collection_marks SET deleting_since = now()")
    with pytest.raises(PayloadUnavailable, match="being collected"):
        store.put_verified(value)
    assert set(_marks()) == {ref.key}
    # The next run finishes the delete, after which the value uploads afresh.
    assert _run(store).deleted.objects == 1
    assert store.get(store.put_verified(value)) == value


def test_a_claim_waiting_on_the_sweep_is_refused_once_the_sweep_takes_the_mark(objects):
    """The interleaving the claim is written for: the sweep has locked a
    mark to move it to deleting, and a writer claims the key meanwhile. The
    claim waits, sees the mark deleting when it gets the row, and refuses."""
    store = objects
    key = store.put_verified(["contended"]).key
    _age(store)
    _run(store)
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url) as sweeper, psycopg.connect(url, autocommit=True) as writer:
        sweeper.execute("UPDATE payload_collection_marks SET deleting_since = now()")
        outcome: list[BaseException | None] = []

        def claim() -> None:
            try:
                writer.execute("SELECT payload_reference_claim(ARRAY[%s])", (key,))
                outcome.append(None)
            except psycopg.Error as exc:
                outcome.append(exc)

        thread = threading.Thread(target=claim)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive(), "the claim should wait on the sweep's lock"
        sweeper.commit()
        thread.join(10)
    assert len(outcome) == 1 and isinstance(outcome[0], psycopg.errors.ObjectInUse)


def test_a_mark_a_writer_is_claiming_is_skipped_by_the_sweep(objects):
    store = objects
    key = store.put_verified(["claimed"]).key
    _age(store)
    _run(store)
    with psycopg.connect(os.environ["DATABASE_URL"]) as writer:
        writer.execute("SELECT payload_reference_claim(ARRAY[%s])", (key,))
        # The writer has not committed: the sweep does not wait on it and
        # does not take the key. The run stops after its one sweep batch,
        # because marking would wait on the writer's claim (the key is still
        # unreferenced as the run sees it), as an insert of a key another
        # transaction is deleting waits for that transaction to end.
        calls: list[int] = []
        swept = collect(
            store.objects,
            grace=GRACE,
            settle=datetime.timedelta(0),
            dry_run=False,
            stop=lambda: bool(calls.append(1)) or len(calls) > 1,
        )
        assert swept.deleted.objects == 0
        writer.commit()
    assert key in memory(store).stored and _marks() == {}


def test_a_mark_waits_for_a_transaction_open_when_it_was_armed(objects):
    """A transaction that began before a mark existed may have named the
    key without claiming it. Its reference is visible only once it commits,
    so the sweep waits for it to end."""
    store = objects
    key = store.put_verified(["unreferenced"]).key
    _age(store)
    with psycopg.connect(os.environ["DATABASE_URL"]) as open_writer:
        open_writer.execute("SELECT pg_current_xact_id()")
        _run(store)
        held = _run(store)
        assert (held.deleted.objects, held.waiting.objects) == (0, 1)
        open_writer.rollback()
    assert _run(store).deleted.objects == 1
    assert key not in memory(store).stored


def test_a_transaction_in_another_database_does_not_hold_a_mark(objects):
    """Only a transaction in this database can write a reference here. One
    open in another database on the same server, as a parallel test
    worker's or another application's is, does not hold a mark back."""
    store = objects
    key = store.put_verified(["unreferenced"]).key
    _age(store)
    elsewhere = make_conninfo(os.environ["DATABASE_URL"], dbname="postgres")
    with psycopg.connect(elsewhere) as other_database:
        other_database.execute("SELECT pg_current_xact_id()")
        _run(store)
        swept = _run(store)
        assert (swept.deleted.objects, swept.waiting.objects) == (1, 0)
    assert key not in memory(store).stored


def test_a_delete_that_fails_is_finished_by_a_later_run(objects):
    store = objects
    key = store.put_verified(["unreferenced"]).key
    _age(store)
    _run(store)
    memory(store).fail_delete = True
    failed = _run(store)
    assert (failed.deleted.objects, failed.failed) == (0, 1)
    assert _marks()[key]["deleting_since"] is not None
    memory(store).fail_delete = False
    assert _run(store).deleted.objects == 1
    assert _marks() == {} and key not in memory(store).stored


def test_a_directory_store_lists_its_objects_with_when_they_were_written(tmp_path):
    store = PayloadStore(FilesystemObjects(tmp_path))
    ref = store.put_verified([1])
    week_ago = datetime.datetime.now(datetime.UTC) - 7 * DAY
    os.utime(tmp_path / ref.key, (week_ago.timestamp(), week_ago.timestamp()))
    [[(key, size, written)]] = list(store.objects.listing())
    assert (key, size) == (ref.key, ref.size)
    assert abs(written - week_ago) < datetime.timedelta(seconds=1)


def test_every_payload_column_is_read_by_the_collector():
    """A new place a row names a payload object must be read by the
    collector, or the collector deletes what it names. Column names are the
    convention every reference holder uses."""
    tables = {t["tablename"] for t in db.query("SELECT tablename FROM pg_tables")}
    columns = {
        (r["table_name"], r["column_name"])
        for r in db.query(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'bytea' "
            "AND column_name LIKE '%\\_object'"
        )
        if r["table_name"] in tables
    }
    assert columns and columns <= {(r.table, r.digest) for r in REFERENCES}


def test_collection_is_scheduled_daily_unless_off(set_config):
    scheduling._schedule_storage_upkeep("2026-12-09T04:00")
    scheduling._schedule_storage_upkeep("2026-12-09T05:00")
    rows = db.query("SELECT dedupe_key FROM tasks WHERE kind = 'collect_payloads'")
    assert [r["dedupe_key"] for r in rows] == ["collect-payloads:2026-12-09"]

    db.execute("DELETE FROM tasks")
    set_config("payload_collection_mode", "off")
    scheduling._schedule_storage_upkeep("2026-12-10T04:00")
    assert db.query("SELECT 1 FROM tasks WHERE kind = 'collect_payloads'") == []


def test_the_task_runs_dry_by_default_and_collects_when_set(set_config, objects):
    import asyncio

    store = objects
    key = store.put_verified(["unreferenced"]).key
    _age(store)
    task = make_task(payload_collection.KIND, status="running")
    asyncio.run(payload_collection.handle_collect_payloads(task, {}))
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task,))["progress"]
    assert progress["dry_run"] is True and progress["marked"]["objects"] == 1
    assert "would mark 1" in progress["label"]
    assert _marks() == {}

    set_config("payload_collection_mode", "collect")
    set_config("payload_collection_settle_hours", 1)
    asyncio.run(payload_collection.handle_collect_payloads(task, {}))
    assert set(_marks()) == {key}
    db.execute("UPDATE payload_collection_marks SET marked_at = marked_at - interval '2 hours'")
    asyncio.run(payload_collection.handle_collect_payloads(task, {}))
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task,))["progress"]
    assert progress["deleted"]["objects"] == 1 and key not in memory(store).stored


def test_the_collectable_keys_are_exactly_the_payload_shapes():
    digest = "c" * 64
    refs: dict[int, set[bytes]] = {2: set(), 3: {bytes.fromhex(digest)}}
    assert collection._is_referenced(_v3(digest), refs) is True
    assert collection._is_referenced(_v2(digest), refs) is False
    assert collection._is_referenced(f"payloads/v1/sha256/{digest}.json.gz", refs) is False
    for other in (
        f"payloads/v1/sha256/{digest}.json",
        f"payloads/v3/sha256/{digest}.json.gz",
        f"uploads/v1/x/0/{digest}",
        "payloads/v3/sha256/short.json",
    ):
        assert collection._is_referenced(other, refs) is None
