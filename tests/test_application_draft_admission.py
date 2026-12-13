from __future__ import annotations

import pytest

from api import db, events, task_admission
from api.task_priority import Priority
from tests.application_support import _available_owner_key as _available_owner_key
from tests.application_support import board_job_for
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import user_id_for_subject
from tests.resume_support import create_text_resume


class TestOneDraftAtATime:
    def test_a_second_request_while_the_first_runs_is_refused_and_the_view_shows_it(
        self, client, user_headers
    ):
        """The page disabled the button only while it remembered its own
        task id, so a reload could queue the same drafts twice while the
        first parked on the provider's batch."""
        uid = user_id_for_subject("test-user")
        job_id = board_job_for(uid, "https://job-boards.greenhouse.io/anthropic/jobs/6")
        create_text_resume(client, json={"name": "master", "text": "Alice."}, headers=user_headers)
        r = client.post(f"/v1/user/jobs/{job_id}/application/draft", json={}, headers=user_headers)
        assert r.status_code == 202
        task_id = r.json()["task_id"]
        r = client.post(f"/v1/user/jobs/{job_id}/application/draft", json={}, headers=user_headers)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {
            "code": "IN_PROGRESS",
            "message": "drafts for this job are already being written",
            "task_id": task_id,
        }
        view = client.get(f"/v1/user/jobs/{job_id}/application", headers=user_headers).json()
        assert (view["task"]["id"], view["task"]["status"]) == (task_id, "pending")
        # Parked on the batch is still in flight.
        db.execute("UPDATE tasks SET status = 'awaiting_batch' WHERE id = %s", (task_id,))
        assert (
            client.post(
                f"/v1/user/jobs/{job_id}/application/draft", json={}, headers=user_headers
            ).status_code
            == 409
        )
        # Done: the view carries no task and the next request queues.
        db.execute("UPDATE tasks SET status = 'done' WHERE id = %s", (task_id,))
        view = client.get(f"/v1/user/jobs/{job_id}/application", headers=user_headers).json()
        assert view["task"] is None
        assert (
            client.post(
                f"/v1/user/jobs/{job_id}/application/draft", json={}, headers=user_headers
            ).status_code
            == 202
        )
        # The event a page matches on names the job, not only the task.
        row = db.query_one(
            f"SELECT {events.TASK_EVENT_COLUMNS} FROM tasks WHERE id = %s", (task_id,)
        )
        assert row is not None
        event = events.task_event(row)["task"]
        assert event["job_id"] == job_id and event["user_id"] == uid and event["status"] == "done"


def test_admission_outside_a_transaction_is_refused():
    """`admit` locks the subject's row until its caller commits. Called with
    no transaction open, each statement would commit on its own and the lock
    that keeps two requests from both queueing would hold for nothing."""
    with pytest.raises(RuntimeError):
        task_admission.admit(
            "application_draft", {"user_id": 1, "job_id": 1}, {}, priority=Priority.INTERACTIVE
        )
