"""An admin's actions on a task: retry one that ended (api.task_admission.retry),
cancel one with everything below it (api.queue.cancel_tree), and read what
is below it (api.queue.children). Each is recorded in the task's history."""

from __future__ import annotations

import pytest

from api import db, queue, task_admission
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.sources import make_source


def _add(kind: str, payload: dict) -> int:
    task_id = queue.enqueue(kind, payload)
    assert task_id is not None
    return task_id


def _end(task_id: int, status: str, error: str | None = None) -> None:
    db.execute("UPDATE tasks SET status = %s, error = %s WHERE id = %s", (status, error, task_id))


def _history(task_id: int) -> list[tuple[str, dict | None]]:
    return [
        (r["event"], r["detail"])
        for r in db.query(
            "SELECT event, detail FROM task_events WHERE task_id = %s ORDER BY id", (task_id,)
        )
    ]


def _task(task_id: int) -> dict:
    row = db.query_one("SELECT * FROM tasks WHERE id = %s", (task_id,))
    assert row is not None
    return row


def _retry(client, admin_headers, task_id: int):
    return client.post(f"/v1/admin/tasks/{task_id}/retry", headers=admin_headers)


def test_a_retry_is_a_new_task_and_the_ended_one_keeps_its_ending(client, admin_headers):
    source = _add(
        "run_filter",
        {"user_id": 3, "below": 41, "batch_ids": [], "batch_collection_checkpointed": True},
    )
    _end(source, "failed", "model answered 500")

    r = _retry(client, admin_headers, source)
    assert r.status_code == 201, r.text
    retry = r.json()["task_id"]
    assert r.json() == {"task_id": retry, "retry_of": source}

    copy = _task(retry)
    assert (copy["kind"], copy["status"], copy["attempts"]) == ("run_filter", "pending", 0)
    # The run's batch bookkeeping stays with the run; the resume place is
    # the work's, so the copy continues from it.
    assert copy["payload"] == {"user_id": 3, "below": 41}
    assert copy["dedupe_key"] == task_admission.retry_key(source)
    ended = _task(source)
    assert (ended["status"], ended["error"]) == ("failed", "model answered 500")

    assert _history(source)[-1] == ("retried", {"retry": retry})
    # The admin who asked is waiting on it (api.task_priority).
    assert copy["priority"] == 1
    assert _history(retry) == [("enqueued", {"dedupe_key": f"retry:{source}", "priority": 1})]


def test_a_task_is_retried_once(client, admin_headers):
    source = _add("run_filter", {})
    _end(source, "cancelled")
    first = _retry(client, admin_headers, source).json()["task_id"]

    again = _retry(client, admin_headers, source)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "ALREADY_RETRIED"
    assert again.json()["detail"]["task_id"] == first
    assert [e for e, _ in _history(source)].count("retried") == 1


@pytest.mark.parametrize(
    ("payload", "status", "version", "code"),
    [
        ({}, "pending", 1, "NOT_ENDED"),
        ({}, "done", 1, "NOT_ENDED"),
        ({"batch_ids": ["batch_a"]}, "failed", 1, "PROVIDER_WORK"),
        ({"payload_recovery": {"reason": "payload_unavailable"}}, "failed", 1, "PAYLOAD_RECOVERY"),
        ({}, "failed", 99, "PAYLOAD_VERSION"),
    ],
)
def test_a_refused_retry_says_why_and_writes_nothing(
    client, admin_headers, payload, status, version, code
):
    source = _add("run_filter", payload)
    _end(source, status)
    db.execute("UPDATE tasks SET payload_version = %s WHERE id = %s", (version, source))
    before = db.query_one("SELECT count(*) AS n FROM tasks")

    r = _retry(client, admin_headers, source)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == code
    assert r.json()["detail"]["message"]
    assert db.query_one("SELECT count(*) AS n FROM tasks") == before
    assert "retried" not in [e for e, _ in _history(source)]


def test_a_chunk_is_retried_through_its_parent(client, admin_headers):
    parent = _add("run_filter", {})
    chunk = _add("run_filter_chunk", {"parent_id": parent})
    _end(chunk, "failed")
    r = _retry(client, admin_headers, chunk)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "CHILD"


def test_a_retried_pull_waits_for_the_pull_in_flight(client, admin_headers):
    """A pull is admitted once per board, retry or not."""
    name = make_source()
    ended = _add("ingest_source", {"source": name})
    _end(ended, "failed", "board answered 500")
    in_flight = _add("ingest_source", {"source": name})

    r = _retry(client, admin_headers, ended)
    assert r.status_code == 409
    assert r.json()["detail"] | {"message": ""} == {
        "code": "IN_FLIGHT",
        "message": "",
        "task_id": in_flight,
    }

    _end(in_flight, "done")
    r = _retry(client, admin_headers, ended)
    assert r.status_code == 201
    assert _task(r.json()["task_id"])["payload"] == {"source": name}


def test_retrying_a_task_that_does_not_exist_is_refused(client, admin_headers):
    assert _retry(client, admin_headers, 999999999).status_code == 404


def test_the_queue_says_which_rows_a_retry_reaches(client, admin_headers):
    failed = _add("run_filter", {})
    _end(failed, "failed")
    chunk = _add("run_filter_chunk", {"parent_id": failed})
    _end(chunk, "failed")
    pending = _add("run_filter", {})
    rows = client.get("/v1/admin/tasks", headers=admin_headers).json()["rows"]
    retryable = {r["id"]: r["retryable"] for r in rows}
    assert retryable == {failed: True, chunk: False, pending: False}


def _tree() -> dict[str, int]:
    """A parent waiting on three chunks, one of which split again, and a
    task outside the tree."""
    parent = _add("run_filter", {})
    _end(parent, "waiting")
    pending = _add("run_filter_chunk", {"parent_id": parent})
    running = _add("run_filter_chunk", {"parent_id": parent})
    _end(running, "running")
    done = _add("run_filter_chunk", {"parent_id": parent})
    _end(done, "done")
    grandchild = _add("run_filter_chunk", {"parent_id": running})
    outside = _add("run_filter", {})
    return {
        "parent": parent,
        "pending": pending,
        "running": running,
        "done": done,
        "grandchild": grandchild,
        "outside": outside,
    }


def test_a_tree_is_cancelled_at_once_and_what_ended_keeps_its_ending(client, admin_headers):
    tree = _tree()
    r = client.post(f"/v1/admin/tasks/{tree['parent']}/cancel-tree", headers=admin_headers)
    assert r.status_code == 200, r.text
    reached = [tree[k] for k in ("parent", "pending", "running", "grandchild")]
    assert sorted(r.json()["cancelled"]) == sorted(reached)

    assert (_task(tree["parent"])["status"], _task(tree["parent"])["error"]) == (
        "cancelled",
        "cancelled by admin",
    )
    for task_id in reached[1:]:
        row = _task(task_id)
        assert (row["status"], row["error"]) == (
            "cancelled",
            f"cancelled with task {tree['parent']}",
        )
        assert _history(task_id)[-1] == (
            "cancelled",
            {"error": f"cancelled with task {tree['parent']}"},
        )
    assert _task(tree["done"])["status"] == "done"
    assert _task(tree["outside"])["status"] == "pending"

    again = client.post(f"/v1/admin/tasks/{tree['parent']}/cancel-tree", headers=admin_headers)
    assert again.json() == {"cancelled": []}
    missing = client.post("/v1/admin/tasks/999999999/cancel-tree", headers=admin_headers)
    assert missing.status_code == 404


def test_a_task_lists_what_is_below_it_with_its_last_step_and_the_trees_status(
    client, admin_headers
):
    tree = _tree()
    url = f"/v1/admin/tasks/{tree['parent']}/children"
    first = client.get(url, params={"first": 2}, headers=admin_headers).json()
    assert [n["id"] for n in first["nodes"]] == [tree["pending"], tree["running"]]
    assert first["nodes"][0]["last_step"]["event"] == "enqueued"
    assert first["total_count"] == 3 and first["page_info"]["has_next_page"] is True
    # Below it at any depth: the grandchild counts.
    assert first["statuses"] == {"pending": 2, "running": 1, "done": 1}
    assert list(first["statuses"]) == ["running", "pending", "done"]
    assert first["status"] == "running"

    rest = client.get(
        url,
        params={"first": 2, "after": first["page_info"]["end_cursor"]},
        headers=admin_headers,
    ).json()
    assert [n["id"] for n in rest["nodes"]] == [tree["done"]]
    assert rest["page_info"]["has_next_page"] is False

    queue.cancel_tree(tree["parent"], ("pending", "running", "waiting"), "cancelled by admin")
    after = client.get(url, params={"first": 10}, headers=admin_headers).json()
    assert after["status"] == "cancelled"
    assert after["nodes"][0]["last_step"]["event"] == "cancelled"

    leaf = client.get(
        f"/v1/admin/tasks/{tree['outside']}/children", params={"first": 10}, headers=admin_headers
    ).json()
    assert (leaf["nodes"], leaf["total_count"], leaf["statuses"], leaf["status"]) == (
        [],
        0,
        {},
        None,
    )
    missing = client.get(
        "/v1/admin/tasks/999999999/children", params={"first": 10}, headers=admin_headers
    )
    assert missing.status_code == 404


def test_every_status_has_a_place_in_how_a_tree_reads():
    assert sorted(queue.TREE_PRECEDENCE) == sorted(task_admission.TASK_STATUSES)
