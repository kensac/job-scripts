"""Every step a task takes is recorded beside the row it changed
(api.task_history), so a retry, reap, deferral or change of worker no longer
erases the step before it."""

from __future__ import annotations

import datetime

import psycopg
import pytest

from api import db, queue, task_history, worker
from api.config_keys.fleet import TASK_MAX_ATTEMPTS
from api.worker_lifecycle import drain
from tasks import runtime as tasks_runtime
from tasks.runtime import Deferred
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.worker_queue_support import _clear_claim as _clear_claim
from tests.worker_queue_support import hold_claim, reclaim_elsewhere

pytestmark = pytest.mark.usefixtures("_clear_claim")


def _history(task_id: int) -> list[dict]:
    return db.query(
        "SELECT event, worker, attempt, detail FROM task_events WHERE task_id = %s ORDER BY id",
        (task_id,),
    )


def _events(task_id: int) -> list[str]:
    return [e["event"] for e in _history(task_id)]


def test_an_enqueue_records_its_key_and_parent_and_a_lost_race_records_nothing():
    task_id = queue.enqueue("run_filter_chunk", {"parent_id": 7}, dedupe_key="cycle-1")
    assert queue.enqueue("run_filter_chunk", {"parent_id": 7}, dedupe_key="cycle-1") is None
    assert _history(task_id) == [
        {
            "event": "enqueued",
            "worker": None,
            "attempt": 0,
            "detail": {"dedupe_key": "cycle-1", "parent_id": 7},
        }
    ]
    assert db.query_one("SELECT count(*) AS n FROM task_events")["n"] == 1


@pytest.mark.asyncio
async def test_a_transient_failure_and_the_retry_after_it_are_both_kept(monkeypatch):
    """The row ends done with attempts 2 and no error; only the history says
    the first run died on the database, in the error's whole text however
    long it is."""
    runs = []

    async def flaky(task_id, payload):
        runs.append(task_id)
        if len(runs) == 1:
            raise psycopg.OperationalError(f"consuming input failed: {'.' * 300} EOF detected")

    monkeypatch.setitem(worker.HANDLERS, "run_filter", flaky)
    task_id = queue.enqueue("run_filter", {})
    assert await worker.run_once() is True
    assert await worker.run_once() is True

    history = _history(task_id)
    assert [e["event"] for e in history] == ["enqueued", "claimed", "requeued", "claimed", "done"]
    assert [e["attempt"] for e in history] == [0, 1, 1, 2, 2]
    assert {e["worker"] for e in history[1:]} == {worker.WORKER_NAME}
    assert "EOF detected" in history[2]["detail"]["error"]
    assert history[4]["detail"] is None
    row = db.query_one("SELECT status, error FROM tasks WHERE id = %s", (task_id,))
    assert (row["status"], row["error"]) == ("done", None)


@pytest.mark.asyncio
async def test_a_failure_keeps_its_error(monkeypatch):
    async def broken(task_id, payload):
        raise ValueError("unparsable model output")

    monkeypatch.setitem(worker.HANDLERS, "run_filter", broken)
    task_id = queue.enqueue("run_filter", {})
    assert await worker.run_once() is True
    history = _history(task_id)
    assert [e["event"] for e in history] == ["enqueued", "claimed", "failed"]
    assert history[-1]["detail"] == {"error": "unparsable model output"}


@pytest.mark.asyncio
async def test_a_deferral_names_the_worker_and_when_the_slot_opens(monkeypatch):
    """The deferral clears the row's worker and gives the attempt back, so
    the event takes the worker from the claim it ended."""
    opens = datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)

    async def wait(task_id, payload):
        raise Deferred(opens)

    monkeypatch.setitem(worker.HANDLERS, "ingest_source", wait)
    task_id = queue.enqueue("ingest_source", {"source": "x"})
    assert await worker.run_once() is True

    deferred = _history(task_id)[-1]
    assert deferred["event"] == "deferred"
    assert deferred["worker"] == worker.WORKER_NAME
    assert deferred["attempt"] == 0
    recorded = datetime.datetime.fromisoformat(deferred["detail"]["not_before"])
    assert abs((recorded - opens).total_seconds()) < 1


def test_the_reaper_records_the_worker_it_took_the_task_from():
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    db.execute(
        "UPDATE tasks SET worker = 'gone-host', last_heartbeat = now() - interval '20 minutes' "
        "WHERE id = %s",
        (task_id,),
    )
    worker.reap_stale_tasks()
    reaped = _history(task_id)[-1]
    assert (reaped["event"], reaped["worker"], reaped["attempt"]) == ("reaped", "gone-host", 1)


def test_a_worker_lost_for_good_is_failed_with_the_reapers_error():
    task_id = queue.enqueue("run_filter", {})
    db.execute(
        "UPDATE tasks SET status = 'running', worker = 'gone-host', attempts = %s, "
        "last_heartbeat = now() - interval '20 minutes' WHERE id = %s",
        (TASK_MAX_ATTEMPTS.read(), task_id),
    )
    worker.reap_stale_tasks()
    failed = _history(task_id)[-1]
    assert failed["event"] == "failed" and failed["worker"] == "gone-host"
    assert "worker lost" in failed["detail"]["error"]


def test_a_release_at_shutdown_is_recorded():
    """What a deploy does to a running task, invisible in the row because the
    attempt is given back."""
    mine = queue.enqueue("run_filter", {})
    worker._claim_task()
    db.execute(drain.RELEASE_SQL, (mine, worker.WORKER_NAME, 1, "window_closed"))
    assert _history(mine)[-1] == {
        "event": "released",
        "worker": worker.WORKER_NAME,
        "attempt": 0,
        "detail": {"reason": "window_closed"},
    }


def test_a_release_after_the_claim_moved_on_records_nothing():
    taken = queue.enqueue("run_filter", {})
    worker._claim_task()
    reclaim_elsewhere(taken)
    db.execute(drain.RELEASE_SQL, (taken, worker.WORKER_NAME, 1, "window_closed"))
    assert _events(taken) == ["enqueued", "claimed"]


def test_a_finish_refused_by_the_claim_records_nothing():
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    hold_claim(task_id)
    reclaim_elsewhere(task_id)
    tasks_runtime.finish(task_id, "done")
    assert _events(task_id) == ["enqueued", "claimed"]


def test_a_cancel_records_its_reason_on_every_task_it_reached():
    first = queue.enqueue("run_filter", {})
    second = queue.enqueue("run_filter", {})
    queue.cancel(("pending",), ids=[first, second], reason="cancelled by admin")
    for task_id in (first, second):
        assert _history(task_id)[-1]["event"] == "cancelled"
        assert _history(task_id)[-1]["detail"] == {"error": "cancelled by admin"}


def test_a_checkpoint_that_stores_a_place_is_a_step_and_progress_is_not():
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    hold_claim(task_id)
    tasks_runtime.set_progress(task_id, 1, 10, "one of ten")
    assert tasks_runtime.checkpoint(task_id, 2, 10, "two of ten")
    assert tasks_runtime.checkpoint(task_id, 3, 10, "batch 3", payload={"below": 41})
    history = _history(task_id)
    assert [e["event"] for e in history] == ["enqueued", "claimed", "checkpointed"]
    assert history[-1]["detail"] == {"label": "batch 3"}


def test_a_batch_wait_records_its_batches_and_its_resume():
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    hold_claim(task_id)
    assert tasks_runtime.park_awaiting_batch(task_id, ["batch_a", "batch_b"])
    tasks_runtime.resume_parked(task_id)
    history = _history(task_id)
    assert [e["event"] for e in history] == ["enqueued", "claimed", "parked", "resumed"]
    assert history[2]["detail"] == {"batch_ids": ["batch_a", "batch_b"]}


def test_a_parent_records_its_wait_and_how_its_chunks_ended():
    parent = queue.enqueue("run_filter", {})
    worker._claim_task()
    hold_claim(parent)
    chunk = queue.enqueue("run_filter_chunk", {"parent_id": parent})
    tasks_runtime.park_waiting(parent, 1, "1 chunk")
    tasks_runtime.set_current_claim(None)
    db.execute("UPDATE tasks SET status = 'failed' WHERE id = %s", (chunk,))
    tasks_runtime.maybe_finalize_parent(parent, {})
    history = _history(parent)
    assert [e["event"] for e in history] == ["enqueued", "claimed", "waiting", "failed"]
    assert history[-1]["detail"] == {"error": "1 chunk(s) failed"}


def test_a_step_that_writes_no_task_row_is_recorded_beside_it():
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    task_history.record(task_id, "checkpointed", worker="w1", detail={"label": "by hand"})
    assert _history(task_id)[-1] == {
        "event": "checkpointed",
        "worker": "w1",
        "attempt": 1,
        "detail": {"label": "by hand"},
    }
    with pytest.raises(ValueError):
        task_history.record(task_id, "no-such-step")


def test_the_admin_reads_a_tasks_history_as_a_connection(client, admin_headers):
    task_id = queue.enqueue("run_filter", {})
    worker._claim_task()
    tasks_runtime.finish(task_id, "done")

    first = client.get(
        f"/v1/admin/tasks/{task_id}/events", params={"first": 2}, headers=admin_headers
    ).json()
    assert [n["event"] for n in first["nodes"]] == ["enqueued", "claimed"]
    assert first["total_count"] == 3 and first["page_info"]["has_next_page"] is True

    rest = client.get(
        f"/v1/admin/tasks/{task_id}/events",
        params={"first": 2, "after": first["page_info"]["end_cursor"]},
        headers=admin_headers,
    ).json()
    assert [n["event"] for n in rest["nodes"]] == ["done"]
    assert rest["page_info"]["has_next_page"] is False


def test_the_history_of_a_task_that_does_not_exist_is_refused(client, admin_headers):
    missing = client.get(
        "/v1/admin/tasks/999999999/events", params={"first": 10}, headers=admin_headers
    )
    assert missing.status_code == 404
