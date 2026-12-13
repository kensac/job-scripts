"""A task is claimed only by an image that reads its payload's shape.

During a roll two images share the queue. Each task is stamped with the
payload version its kind's writers declared (core.payload_versions), and a
worker claims only a version its handler reads, so neither image reads a
payload written for the other's shape. A task no live worker can read is
reported, since the claim leaves it waiting.
"""

from __future__ import annotations

import datetime

import pytest

from api import db, queue, worker
from api.health import fleet as fleet_health
from api.health import queue as queue_health
from core import payload_versions
from core.payload_versions import PayloadVersions
from tests.worker_queue_support import _clear_claim as _clear_claim

pytestmark = pytest.mark.usefixtures("_clear_claim")

KIND = "run_filter"


def _declare(monkeypatch: pytest.MonkeyPatch, versions: PayloadVersions) -> None:
    monkeypatch.setattr(payload_versions, "DECLARED", {KIND: versions})


def _stamped(task_id: int | None) -> int:
    row = db.query_one("SELECT payload_version FROM tasks WHERE id = %s", (task_id,))
    assert row is not None
    return row["payload_version"]


def _task_at(version: int, *, age_minutes: float = 0) -> int:
    """A task as an image writing `version` enqueued it."""
    task_id = queue.enqueue(KIND, {"user_id": 1})
    assert task_id is not None
    db.execute(
        "UPDATE tasks SET payload_version = %s, created_at = now() - make_interval(mins => %s) "
        "WHERE id = %s",
        (version, age_minutes, task_id),
    )
    return task_id


# --- the declaration ---------------------------------------------------------


def test_a_kind_never_declared_writes_and_reads_version_one():
    assert payload_versions.current("a_kind_nobody_declared") == 1
    assert payload_versions.readable(["a_kind_nobody_declared"]) == {"a_kind_nobody_declared": [1]}


def test_a_bumped_kind_reads_every_version_from_its_oldest(monkeypatch):
    _declare(monkeypatch, PayloadVersions(current=3, oldest_read=2))
    assert payload_versions.current(KIND) == 3
    assert payload_versions.readable([KIND]) == {KIND: [2, 3]}


@pytest.mark.parametrize(("current", "oldest_read"), [(1, 2), (0, 0), (2, 0)])
def test_a_declaration_that_reads_nothing_it_writes_is_refused(current, oldest_read):
    with pytest.raises(ValueError):
        PayloadVersions(current=current, oldest_read=oldest_read)


# --- enqueue stamps, the claim filters ---------------------------------------


def test_enqueue_stamps_the_version_the_kind_writes(monkeypatch):
    assert _stamped(queue.enqueue(KIND, {"user_id": 1})) == 1
    _declare(monkeypatch, PayloadVersions(current=2))
    assert _stamped(queue.enqueue(KIND, {"user_id": 1})) == 2


def test_an_old_image_leaves_a_new_shape_to_a_rolled_host():
    """This image reads only version 1: a version 2 task a rolled host wrote
    is not claimed here, and the version 1 task behind it is."""
    newer = _task_at(2)
    older = _task_at(1)
    claimed = worker._claim_task()
    assert claimed is not None and claimed["id"] == older
    assert claimed["payload_version"] == 1
    assert worker._claim_task() is None
    row = db.query_one("SELECT status FROM tasks WHERE id = %s", (newer,))
    assert row is not None and row["status"] == "pending"


def test_a_rolled_image_reads_both_shapes_while_it_still_reads_the_old(monkeypatch):
    _declare(monkeypatch, PayloadVersions(current=2, oldest_read=1))
    first = _task_at(1)
    second = _task_at(2)
    assert {worker._claim_task()["id"], worker._claim_task()["id"]} == {first, second}


def test_a_version_the_image_stopped_reading_waits(monkeypatch):
    _declare(monkeypatch, PayloadVersions(current=2, oldest_read=2))
    _task_at(1)
    assert worker._claim_task() is None


# --- what the detectors make of it -------------------------------------------


def _live_worker(name: str, reads: dict[str, list[int]] | None, *, release: str = "r1") -> None:
    db.execute(
        "INSERT INTO worker_status (name, started_at, last_seen, release, payload_reads, "
        "payload_reads_release) VALUES (%s, now(), now(), %s, %s, %s)",
        (name, release, None if reads is None else db.jsonb(reads), release),
    )


def _unreadable() -> set[tuple[str, tuple[int, ...]]]:
    return {
        (f["subject"], tuple(f["detail"]["versions"])) for f in queue_health._unreadable_tasks()
    }


def test_a_task_no_live_worker_reads_is_reported_by_kind_and_version():
    _live_worker("test-reads-v1", {KIND: [1]})
    _task_at(2, age_minutes=30)
    _task_at(1, age_minutes=30)
    assert _unreadable() == {(KIND, (2,))}


def test_a_task_some_live_worker_reads_is_not_reported():
    _live_worker("test-reads-v1", {KIND: [1]})
    _live_worker("test-reads-v2", {KIND: [1, 2]})
    _task_at(2, age_minutes=30)
    assert _unreadable() == set()


def test_a_worker_on_an_image_older_than_the_report_counts_as_reading_everything():
    """It wrote no report, or one an older image left behind and its release
    has since moved past."""
    _live_worker("test-no-report", None)
    _task_at(2, age_minutes=30)
    assert _unreadable() == set()
    db.execute("DELETE FROM worker_status WHERE name = 'test-no-report'")
    _live_worker("test-stale-report", {KIND: [1]})
    db.execute("UPDATE worker_status SET release = 'r0' WHERE name = 'test-stale-report'")
    assert _unreadable() == set()


def test_a_task_younger_than_the_stall_window_is_not_reported_yet():
    _live_worker("test-reads-v1", {KIND: [1]})
    _task_at(2, age_minutes=1)
    assert _unreadable() == set()


def test_an_idle_worker_is_not_stalled_by_a_version_it_does_not_read():
    _live_worker("test-reads-v1", {KIND: [1]})
    old = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=3)
    task_id = _task_at(2)
    db.execute("UPDATE tasks SET created_at = %s WHERE id = %s", (old, task_id))
    assert "test-reads-v1" not in {f["subject"] for f in fleet_health._stalled_workers()}
    db.execute("UPDATE tasks SET payload_version = 1 WHERE id = %s", (task_id,))
    assert "test-reads-v1" in {f["subject"] for f in fleet_health._stalled_workers()}
