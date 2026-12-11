"""What a waiting parent does once its chunks finish.

The runtime ends the parent and then runs its kind's declared follow-up
(tasks.registry.CHUNKS_FINISHED): after the parent's end has committed,
before the parent's final publish, with a failure logged and the parent
left ended. These pin that order and the two declarations the registry
makes.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from api import db, events
from core.pool import in_transaction
from tasks import registry
from tasks import runtime as tasks_runtime
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_filter, make_user, subscribe
from tests.factories.verdicts import make_verdict


def _status(task_id: int) -> dict[str, Any]:
    row = db.query_one("SELECT status, error FROM tasks WHERE id = %s", (task_id,))
    assert row is not None
    return row


def _chunk(parent: int, status: str) -> int:
    chunk = make_task("run_filter_chunk", {"parent_id": parent}, status=status)
    db.execute("UPDATE tasks SET parent_id = %s WHERE id = %s", (parent, chunk))
    return chunk


@pytest.fixture
def published(monkeypatch) -> list[tuple[str, Any]]:
    """Every step in order: each publish of a task, and each follow-up call
    the tests below record into it."""
    steps: list[tuple[str, Any]] = []
    monkeypatch.setattr(events, "publish_task", lambda task_id: steps.append(("publish", task_id)))
    return steps


def test_the_follow_up_runs_after_the_end_commits_and_before_the_final_publish(published):
    parent = make_task("run_filter", {"user_id": 7}, status="waiting")
    _chunk(parent, "done")

    def follow_up(payload: dict[str, Any]) -> None:
        published.append(("follow_up", payload))
        assert not in_transaction(), "the follow-up runs outside the finalizing transaction"
        assert _status(parent)["status"] == "done", "the parent's end is already committed"

    tasks_runtime.maybe_finalize_parent(parent, {"run_filter": follow_up})

    assert published == [
        ("publish", parent),  # the progress roll-up
        ("follow_up", {"user_id": 7}),
        ("publish", parent),
    ]


def test_a_failed_chunk_ends_the_parent_failed_and_still_runs_the_follow_up(published):
    parent = make_task("reverify_open", {}, status="waiting")
    _chunk(parent, "failed")
    _chunk(parent, "done")
    ran: list[dict[str, Any]] = []

    tasks_runtime.maybe_finalize_parent(parent, {"reverify_open": ran.append})

    assert _status(parent) == {"status": "failed", "error": "1 chunk(s) failed"}
    assert ran == [{}]


def test_a_failing_follow_up_is_logged_and_leaves_the_parent_ended(published, caplog):
    parent = make_task("reverify_open", {}, status="waiting")

    def broken(payload: dict[str, Any]) -> None:
        raise RuntimeError("projection down")

    with caplog.at_level(logging.ERROR, logger="tasks.runtime.lifecycle"):
        tasks_runtime.maybe_finalize_parent(parent, {"reverify_open": broken})

    assert _status(parent)["status"] == "done"
    assert published[-1] == ("publish", parent), "the parent is still published"
    assert "projection down" in caplog.text


@pytest.mark.parametrize("chunk_status", ["pending", "running", "awaiting_batch"])
def test_no_follow_up_while_a_chunk_is_live(published, chunk_status):
    parent = make_task("run_filter", {"user_id": 7}, status="waiting")
    _chunk(parent, chunk_status)
    ran: list[dict[str, Any]] = []

    tasks_runtime.maybe_finalize_parent(parent, {"run_filter": ran.append})

    assert _status(parent)["status"] == "waiting"
    assert ran == []
    assert ("publish", parent) not in published[1:], "only the progress roll-up publishes"


def test_no_follow_up_for_a_parent_no_longer_waiting(published):
    parent = make_task("run_filter", {"user_id": 7}, status="cancelled")
    ran: list[dict[str, Any]] = []

    tasks_runtime.maybe_finalize_parent(parent, {"run_filter": ran.append})

    assert _status(parent)["status"] == "cancelled"
    assert ran == []


def test_a_kind_without_a_declaration_ends_with_nothing_else(published):
    parent = make_task("run_filter", {"user_id": 7}, status="waiting")

    tasks_runtime.maybe_finalize_parent(parent, {})

    assert _status(parent)["status"] == "done"
    assert published == [("publish", parent), ("publish", parent)]


def test_reconcile_runs_the_follow_up_of_a_parent_it_finalizes(published):
    parent = make_task("run_all_filters", {"user_id": 7}, status="waiting")
    ran: list[dict[str, Any]] = []

    tasks_runtime.reconcile_chunks({"run_all_filters": ran.append})

    assert _status(parent)["status"] == "done"
    assert ran == [{"user_id": 7}]


def test_the_registry_declares_a_follow_up_for_each_kind_that_parks():
    """reverify_open and a person's filter runs (run_filter, run_all_filters)
    are the kinds that park waiting on chunks (park_waiting)."""
    assert set(registry.CHUNKS_FINISHED) == {"reverify_open", "run_filter", "run_all_filters"}
    assert set(registry.CHUNKS_FINISHED) <= set(registry.HANDLERS)


@pytest.mark.parametrize("kind", ["run_filter", "run_all_filters"])
def test_a_finished_filter_run_adds_what_now_passes_to_its_persons_working_set(kind):
    source = make_source()
    uid = make_user()
    subscribe(uid, source)
    flt = make_filter(uid)
    job_id, url = make_ready_job(source=source)
    make_verdict(url, "custom", "passed", prompt_hash=flt["prompt_hash"])
    parent = make_task(kind, {"user_id": uid}, status="waiting")

    tasks_runtime.maybe_finalize_parent(parent, registry.CHUNKS_FINISHED)

    assert _status(parent)["status"] == "done"
    assert db.query_one(
        "SELECT 1 FROM user_job_working_set WHERE user_id = %s AND job_id = %s", (uid, job_id)
    )


def test_a_finished_reverification_demotes_the_postings_found_closed():
    source = make_source()
    uid = make_user()
    subscribe(uid, source)
    job_id, _url = make_ready_job(source=source, closed="rejected")
    db.execute("INSERT INTO user_job_working_set (user_id, job_id) VALUES (%s, %s)", (uid, job_id))
    parent = make_task("reverify_open", {}, status="waiting")

    tasks_runtime.maybe_finalize_parent(parent, registry.CHUNKS_FINISHED)

    assert _status(parent)["status"] == "done"
    assert not db.query_one("SELECT 1 FROM user_job_working_set WHERE job_id = %s", (job_id,))
