"""A task on several batches collects the ones that finished and parks again
on the rest.

On 2026-09-04 fourteen filter chunks sat 14 hours parked on batches at 207 of
211 and 76 of 81 requests, holding ~2,900 already-paid verdicts uncollectable
beside them, and 0 of 6,226 new postings reached the board. Every batch is
either read whole or not at all, so the partial unit is the batch: the poll
resumes once some are terminal and the rest have run past
batch_straggler_hours, the handler takes what landed, the worker parks it on
what has not.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import db, worker
from api.config_keys.health import BATCH_STRAGGLER_HOURS
from core.batch import dispatch
from core.batch.progress import BatchProgress
from core.batch.specs import BatchResult
from tasks import batches as tasks_batches
from tasks import runtime
from tasks.runtime import batching
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.tasks import make_task

COMPLETED_LINE = (
    '{"custom_id": "u1", "response": {"status_code": 200, "body": '
    '{"output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}], '
    '"usage": {"total_tokens": 3}}}}'
)


class _FakeClient:
    def __init__(self, states: dict[str, str]):
        self.states = states
        self.batches = SimpleNamespace(retrieve=self._retrieve)
        self.files = SimpleNamespace(content=self._content)

    async def _retrieve(self, batch_id: str):
        state = self.states[batch_id]
        if state == "boom":
            raise RuntimeError("provider unreachable")
        # "unreadable" is a completed batch whose output file cannot be read.
        return SimpleNamespace(
            id=batch_id,
            status="completed" if state == "unreadable" else state,
            output_file_id={"completed": "f1", "unreadable": "lost"}.get(state),
            error_file_id=None,
            request_counts=SimpleNamespace(total=1, completed=1, failed=0),
        )

    async def _content(self, file_id: str):
        if file_id == "lost":
            raise RuntimeError("output file unreachable")
        return SimpleNamespace(text=COMPLETED_LINE)


def _ai_batch(batch_id: str, status: str, hours: float) -> None:
    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, purpose, model, requests, completed, "
        "failed_count, status, submitted_at) VALUES (%s, 'filter', 'm', 1, 0, 0, %s, "
        "now() - make_interval(secs => %s))",
        (batch_id, status, int(hours * 3600)),
    )


def _status(task_id: int) -> str:
    row = db.query_one("SELECT status FROM tasks WHERE id = %s", (task_id,))
    assert row is not None
    return row["status"]


@pytest.mark.asyncio
async def test_collect_finished_batches_takes_terminal_and_reports_the_rest(monkeypatch):
    monkeypatch.setattr(
        dispatch,
        "_client",
        lambda: _FakeClient({"a": "completed", "b": "in_progress", "c": "boom"}),
    )
    results, unfinished = await dispatch.collect_finished_batches(["a", "b", "c"])
    assert results[0].text == "ok" and results[0].batch_id == "a"
    # Unreadable counts as unfinished: a provider blip delays, never drops.
    assert unfinished == ["b", "c"]


@pytest.mark.asyncio
async def test_a_finished_batch_whose_output_cannot_be_read_stays_unfinished(monkeypatch):
    """The download failing is a provider blip like the status call failing:
    the batch beside it is still collected, and this one is asked for again."""
    monkeypatch.setattr(
        dispatch, "_client", lambda: _FakeClient({"a": "completed", "d": "unreadable"})
    )
    results, unfinished = await dispatch.collect_finished_batches(["a", "d"])
    assert [(r.batch_id, r.text) for r in results] == [("a", "ok")]
    assert unfinished == ["d"]


@pytest.mark.asyncio
async def test_collect_pending_rewrites_payload_to_what_is_still_running(monkeypatch):
    tid = make_task("run_filter", {"batch_ids": ["a", "b"]}, status="running")

    async def fake(ids, on_event=None):
        return [BatchResult("u1", batch_id="a")], ["b"]

    monkeypatch.setattr("core.batch.dispatch.collect_finished_batches", fake)
    assert [r.custom_id for r in await runtime.collect_pending(tid, None)] == ["u1"]
    assert runtime.pending_batch_ids(tid) == ["b"]

    async def all_done(ids, on_event=None):
        return [], []

    monkeypatch.setattr("core.batch.dispatch.collect_finished_batches", all_done)
    await runtime.collect_pending(tid, None)
    assert runtime.pending_batch_ids(tid) == []


def test_repark_only_when_ids_remain():
    assert runtime.repark_if_unfinished(make_task("run_filter", {}, status="running")) is False
    tid = make_task("run_filter", {"batch_ids": ["b"]}, status="running")
    assert runtime.repark_if_unfinished(tid) is True
    assert _status(tid) == "awaiting_batch"


@pytest.mark.asyncio
async def test_worker_parks_a_handler_that_returns_with_batches_left(monkeypatch):
    async def partial(task_id, payload):
        batching._record_batch_ids(task_id, ["b"])

    monkeypatch.setitem(worker.HANDLERS, "test_kind", partial)
    tid = runtime.enqueue("test_kind", {})
    assert await worker.run_once() is True
    assert _status(tid) == "awaiting_batch"
    assert runtime.pending_batch_ids(tid) == ["b"]


@pytest.mark.asyncio
async def test_poll_resumes_on_stragglers_only_past_the_configured_hours(monkeypatch):
    async def progress(ids):
        return {
            "a": BatchProgress(status="completed", total=1, completed=1),
            "b": BatchProgress(status="in_progress", total=1),
        }

    monkeypatch.setattr("core.batch.dispatch.batch_progress", progress)
    poll = make_task("poll_batches", {}, status="running")

    # The straggler is younger than the threshold (default 4h): keep waiting.
    young = make_task("run_filter", {"batch_ids": ["a", "b"]}, status="awaiting_batch")
    _ai_batch("a", "completed", 5)
    _ai_batch("b", "in_progress", 1)
    await tasks_batches.handle_poll_batches(poll, {})
    assert _status(young) == "awaiting_batch"

    # Older than the threshold beside a finished sibling: resume to collect.
    db.execute(
        "UPDATE ai_batches SET submitted_at = now() - interval '5 hours' WHERE provider_batch_id = 'b'"
    )
    await tasks_batches.handle_poll_batches(poll, {})
    assert _status(young) == "pending"

    # Nothing finished at all: age alone resumes nothing before the window.
    monkeypatch.setattr(
        "core.batch.dispatch.batch_progress",
        lambda ids: progress_none(),
    )
    none_done = make_task("run_filter", {"batch_ids": ["b"]}, status="awaiting_batch")
    await tasks_batches.handle_poll_batches(poll, {})
    assert _status(none_done) == "awaiting_batch"


async def progress_none():
    return {"b": BatchProgress(status="in_progress", total=1)}


@pytest.mark.asyncio
async def test_past_the_window_a_task_resumes_only_to_collect_something(monkeypatch, set_config):
    """Task 8540662 was resumed 752 times on one batch still
    in_progress past the window: each resume collected nothing and parked
    again. Past the window, a finished batch still resumes even when
    batch_straggler_hours is longer than the window."""

    async def progress(ids):
        return {
            "a": BatchProgress(status="completed", total=1, completed=1),
            "b": BatchProgress(status="in_progress", total=1),
        }

    monkeypatch.setattr("core.batch.dispatch.batch_progress", progress)
    poll = make_task("poll_batches", {}, status="running")
    _ai_batch("a", "completed", 30)
    _ai_batch("b", "in_progress", 30)
    stuck = make_task("run_filter", {"batch_ids": ["b"]}, status="awaiting_batch")
    await tasks_batches.handle_poll_batches(poll, {})
    assert _status(stuck) == "awaiting_batch"
    label = db.query_one("SELECT progress->>%s AS l FROM tasks WHERE id = %s", ("label", poll))["l"]
    assert "1 past the completion window with nothing finished" in label

    set_config("batch_straggler_hours", 48)
    mixed = make_task("run_filter", {"batch_ids": ["a", "b"]}, status="awaiting_batch")
    await tasks_batches.handle_poll_batches(poll, {})
    assert _status(mixed) == "pending"
    assert _status(stuck) == "awaiting_batch"


def test_straggler_hours_is_admin_config(client, admin_headers):
    r = client.put(
        "/v1/admin/config/batch_straggler_hours", json={"value": 6}, headers=admin_headers
    )
    assert r.status_code == 200, r.text
    assert BATCH_STRAGGLER_HOURS.read() == 6


@pytest.mark.asyncio
async def test_a_batch_row_nothing_will_collect_expires_after_the_window(monkeypatch):
    """Batch 8423 sat "validating" for five days after its task failed at
    submission: the poll updates a row only through the task parked on it.
    Past the provider window with no live task, the row reads expired."""

    async def progress(ids):
        return {}

    monkeypatch.setattr("core.batch.dispatch.batch_progress", progress)
    poll = make_task("poll_batches", {}, status="running")
    dead = make_task("run_filter", {"batch_ids": ["orphan"]}, status="failed")
    live = make_task("run_filter", {"batch_ids": ["parked"]}, status="awaiting_batch")
    _ai_batch("orphan", "validating", 30)
    _ai_batch("young", "in_progress", 1)
    _ai_batch("parked", "in_progress", 30)
    db.execute("UPDATE ai_batches SET task_id = %s WHERE provider_batch_id = %s", (dead, "orphan"))
    db.execute("UPDATE ai_batches SET task_id = %s WHERE provider_batch_id = %s", (live, "parked"))
    await tasks_batches.handle_poll_batches(poll, {})
    rows = {
        r["provider_batch_id"]: (r["status"], r["completed_at"])
        for r in db.query("SELECT provider_batch_id, status, completed_at FROM ai_batches")
    }
    # Terminal in both columns: the model health view counts a row without
    # completed_at as in flight.
    assert rows["orphan"][0] == "expired" and rows["orphan"][1] is not None
    # Young, or still parked on by a live task: left to the poll.
    assert rows["young"] == ("in_progress", None) and rows["parked"] == ("in_progress", None)
    label = db.query_one("SELECT progress->>%s AS l FROM tasks WHERE id = %s", ("label", poll))["l"]
    assert "1 orphaned batch row(s) expired" in label


@pytest.mark.asyncio
async def test_same_custom_id_in_distinct_provider_batches_preserves_both_calls(monkeypatch):
    monkeypatch.setattr(
        dispatch, "_client", lambda: _FakeClient({"a": "completed", "b": "completed"})
    )
    results, unfinished = await dispatch.collect_finished_batches(["a", "b"])
    assert unfinished == []
    assert [(r.batch_id, r.custom_id) for r in results] == [("a", "u1"), ("b", "u1")]


@pytest.mark.asyncio
async def test_a_gemini_batch_is_judged_by_its_own_48_hour_window(monkeypatch):
    """Gemini's 24-hour target is best effort and it expires a job only at 48
    hours, so neither the orphan sweep nor the overdue check may give up on it
    at OpenAI's 24."""

    async def progress(ids):
        return {bid: BatchProgress(status="in_progress", total=1) for bid in ids}

    monkeypatch.setattr("core.batch.dispatch.batch_progress", progress)
    poll = make_task("poll_batches", {}, status="running")
    dead = make_task("run_filter", {"batch_ids": []}, status="failed")
    for bid, hours in (("batches/day-old", 30), ("batches/two-days-old", 50)):
        _ai_batch(bid, "in_progress", hours)
        db.execute("UPDATE ai_batches SET task_id = %s WHERE provider_batch_id = %s", (dead, bid))
    waiting = make_task("run_filter", {"batch_ids": ["batches/parked"]}, status="awaiting_batch")
    _ai_batch("batches/parked", "in_progress", 30)
    await tasks_batches.handle_poll_batches(poll, {})
    rows = {
        r["provider_batch_id"]: r["status"]
        for r in db.query("SELECT provider_batch_id, status FROM ai_batches")
    }
    assert rows["batches/day-old"] == "in_progress"
    assert rows["batches/two-days-old"] == "expired"
    label = db.query_one("SELECT progress->>%s AS l FROM tasks WHERE id = %s", ("label", poll))["l"]
    assert "0 past the completion window with nothing finished" in label
    assert _status(waiting) == "awaiting_batch"
