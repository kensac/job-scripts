"""A stopping worker (api.worker_lifecycle.drain): it claims nothing new, lets
what it holds finish within its window, and releases only what is left."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator

import pytest

from api import db, worker
from api.worker_lifecycle import drain
from tests.factories.tasks import make_task

KIND = "drain_probe"


class _Stop:
    """A drain of this worker whose exit is recorded instead of taken."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.exited = threading.Event()
        self._monkeypatch = monkeypatch

    def drain(self, window: float) -> drain.Drain:
        d = drain.Drain(worker.WORKER_NAME, window, worker._held, lambda code: self.exited.set())
        self._monkeypatch.setattr(worker, "_drain", d)
        d.start()
        return d


@pytest.fixture
def stop(monkeypatch) -> _Stop:
    return _Stop(monkeypatch)


@pytest.fixture
def go(monkeypatch) -> Iterator[threading.Event]:
    """The probe's handler runs until this is set."""
    event = threading.Event()

    async def probe(task_id, payload):
        await asyncio.to_thread(event.wait, 30)

    monkeypatch.setitem(worker.HANDLERS, KIND, probe)
    yield event
    event.set()


def _run_one(task_id: int) -> threading.Thread:
    """Claim and run one task on a thread of its own, as the worker's loop
    does, once it is held."""
    thread = threading.Thread(target=lambda: asyncio.run(worker.run_once()), daemon=True)
    thread.start()
    _until(lambda: task_id in worker._in_flight)
    return thread


def _until(condition, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the drain did not get there"
        time.sleep(0.02)


def _row(task_id: int):
    return db.query_one("SELECT status, attempts FROM tasks WHERE id = %s", (task_id,))


def _history(task_id: int) -> list[dict]:
    return db.query(
        "SELECT event, detail FROM task_events WHERE task_id = %s ORDER BY id", (task_id,)
    )


def _ran_before(kind: str, runs: int, seconds: int) -> None:
    """`runs` finished runs of `kind` that each took `seconds`."""
    for _ in range(runs):
        db.execute(
            "UPDATE tasks SET started_at = now() - make_interval(secs => %s + 60), "
            "finished_at = now() - interval '60 seconds' WHERE id = %s",
            (seconds, make_task(kind, status="done")),
        )


def test_a_task_that_finishes_within_the_window_is_not_released(stop, go):
    task_id = make_task(KIND)
    thread = _run_one(task_id)
    stop.drain(30).request()
    _until(lambda: [e["event"] for e in _history(task_id)][-1] == "draining")
    go.set()
    # Ended as soon as its last task did, not when the window closed.
    assert stop.exited.wait(10)
    thread.join(10)
    assert _row(task_id) == {"status": "done", "attempts": 1}
    assert [e["event"] for e in _history(task_id)] == ["claimed", "draining", "done"]
    # Too few runs of the kind to judge by: the task was given the window.
    assert "likely" not in _history(task_id)[1]["detail"]


def test_a_task_still_running_when_the_window_closes_is_released(stop, go):
    task_id = make_task(KIND)
    thread = _run_one(task_id)
    stop.drain(0.5).request()
    assert stop.exited.wait(10)
    assert _row(task_id) == {"status": "pending", "attempts": 0}
    assert _history(task_id)[-1] == {"event": "released", "detail": {"reason": "window_closed"}}
    # The handler ending after the release cannot finish what was handed back.
    go.set()
    thread.join(10)
    assert _row(task_id)["status"] == "pending"


def test_nothing_is_claimed_once_a_stop_is_requested(stop, go):
    waiting = make_task(KIND)
    stop.drain(30).request()
    assert worker._claim_task() is None
    # Holding nothing, it did not wait out the window.
    assert stop.exited.wait(10)
    assert _row(waiting) == {"status": "pending", "attempts": 0}
    assert _history(waiting) == []


def test_a_second_signal_releases_at_once(stop, go):
    task_id = make_task(KIND)
    _run_one(task_id)
    d = stop.drain(60)
    d.request()
    _until(lambda: [e["event"] for e in _history(task_id)][-1] == "draining")
    d.request()
    assert stop.exited.wait(10)
    assert _row(task_id) == {"status": "pending", "attempts": 0}
    assert _history(task_id)[-1]["detail"] == {"reason": "second_signal"}


def test_a_task_its_kind_says_will_not_finish_in_time_is_released_without_waiting(stop, go):
    _ran_before(KIND, 20, seconds=3600)
    task_id = make_task(KIND)
    _run_one(task_id)
    stop.drain(60).request()
    assert stop.exited.wait(10)
    assert _row(task_id) == {"status": "pending", "attempts": 0}
    draining, released = _history(task_id)[-2:]
    assert draining["event"] == "draining" and draining["detail"]["likely"] is False
    assert released["detail"] == {"reason": "would_not_finish"}


def test_likely_to_finish_reads_the_runs_that_outlasted_the_task():
    _ran_before(KIND, drain._FEWEST_RUNS - 1, seconds=10)
    assert drain.likely_to_finish(KIND, elapsed=0, within=60) is None
    _ran_before(KIND, 1, seconds=10)
    assert drain.likely_to_finish(KIND, elapsed=0, within=60) is True
    # Ten seconds in, none of those runs is longer: nothing to judge by.
    assert drain.likely_to_finish(KIND, elapsed=10, within=60) is None
    _ran_before(KIND, drain._FEWEST_RUNS * 2, seconds=600)
    assert drain.likely_to_finish(KIND, elapsed=0, within=60) is False
