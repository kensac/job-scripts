from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from api import db, managed_boards, run_configs
from api.budget import entitlements
from core import pricing
from core.filters import compute_filter_hash
from core.verdicts.ledger import add_ai_result
from tasks import managed_boards as managed_task
from tasks.registry import HANDLERS
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.jobs import make_job, make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import board_config, make_task
from tests.factories.users import (
    make_board_row,
    make_filter,
    make_user,
    subscribe,
    user_id_for_subject,
)
from tests.managed_board_support import allow_managed_board_runs, bootstrapped_board_and_job


def test_worker_registry_declares_managed_board_handler():
    assert HANDLERS["run_managed_board"] is managed_task.handle_run_managed_board
    assert HANDLERS["run_managed_board_batch"] is managed_task.handle_run_managed_board_batch


def test_run_admission_snapshots_board_candidates_and_refuses_overlap(
    client, admin_headers, monkeypatch
):
    allow_managed_board_runs(monkeypatch)
    board, job_id, _url = bootstrapped_board_and_job(client, admin_headers)

    response = client.post(f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers)
    assert response.status_code == 200, response.text
    queued = response.json()
    assert queued["candidate_count"] == 1 and queued["reserved_tokens"] > 0
    payload = db.query_one("SELECT payload FROM tasks WHERE id = %s", (queued["task_id"],))[
        "payload"
    ]
    assert db.query_one("SELECT kind FROM tasks WHERE id = %s", (queued["task_id"],))["kind"] == (
        "run_managed_board_batch"
    )
    assert payload["revision"] == board["revision"]
    assert payload["requested_model"] == "gpt-6-luna"
    assert payload["execution_version"] == 2
    assert payload["inference_transport"] == "batch"
    assert payload["reasoning_effort"] == "low"
    # The starter board holds the preset's prompt unedited, so the title
    # screen written for that prompt screens its run.
    assert payload["title_screens"] == ["levels_roles_occupations_v1"]
    # The board's settings are stored once, not copied into the run.
    assert not {"prompt", "prompt_hash", "on_ambiguous", "sources", "criteria"} & set(payload)
    assert run_configs.with_board_settings(payload)["sources"] == ["managed-source"]
    jobs = managed_boards.run_jobs(payload)
    assert [job["id"] for job in jobs] == [job_id]
    assert jobs[0]["source"] == "managed-source"
    assert jobs[0]["content_query_id"] is not None
    assert "content" not in jobs[0]

    conflict = client.post(f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers)
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == {
        "code": "IN_PROGRESS",
        "message": "this board already has an active run",
        "task_id": queued["task_id"],
    }


def test_a_board_on_an_anthropic_model_is_admitted_with_the_transport_effort(
    client, admin_headers, monkeypatch
):
    """Haiku declares no default effort; the run task requires one, so the
    batch transport's own default, medium, is snapshotted."""
    allow_managed_board_runs(monkeypatch)
    monkeypatch.setattr(
        "api.budget.entitlements.owner_allowed_models",
        lambda groups: ["gpt-6-luna", "claude-haiku-5-5"],
    )
    board, _job_id, _url = bootstrapped_board_and_job(client, admin_headers)
    patched = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        headers=admin_headers,
        json={"expected_revision": board["revision"], "requested_model": "claude-haiku-5-5"},
    )
    assert patched.status_code == 200, patched.text

    response = client.post(f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = db.query_one(
        "SELECT payload FROM tasks WHERE id = %s", (response.json()["task_id"],)
    )["payload"]
    assert payload["requested_model"] == "claude-haiku-5-5"
    assert payload["reasoning_effort"] == "medium"


def test_sponsor_budget_reserves_across_managed_boards(client, admin_headers, monkeypatch):
    allow_managed_board_runs(monkeypatch)
    boards = bootstrapped_board_and_job(client, admin_headers)[0]
    first = client.post(f"/v1/admin/managed-boards/{boards['id']}/run", headers=admin_headers)
    assert first.status_code == 200

    monkeypatch.setattr(
        entitlements, "owner_budget", lambda groups: (True, first.json()["reserved_tokens"])
    )
    listed = client.get("/v1/admin/managed-boards", headers=admin_headers).json()["boards"]
    (second_board,) = [b for b in listed if b["slug"] == "any-field"]
    refused = client.post(
        f"/v1/admin/managed-boards/{second_board['id']}/run", headers=admin_headers
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "BUDGET_EXCEEDED"
    assert db.query_one("SELECT count(*) AS n FROM tasks")["n"] == 1


@pytest.mark.asyncio
async def test_handler_attributes_usage_and_atomically_replaces_projection(monkeypatch):
    """A pre-cutover payload remains receivable through its original live path."""

    monkeypatch.setattr("core.routing.server_key", lambda provider: "test-server-key")
    sponsor = make_user(groups=["jobtracker-admins"])
    source = make_source("managed-source")
    job_id, url = make_ready_job(source=source)
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model, on_ambiguous, fail_closed, criteria) "
        "VALUES ('managed', 'Managed', %s, 'prompt', %s, 'gpt-5.6-luna', 'filter', true, '{}') "
        "RETURNING id, revision",
        (sponsor, compute_filter_hash("prompt", "filter")),
    )
    assert board is not None
    payload = {
        "managed_board_id": board["id"],
        "sponsor_user_id": sponsor,
        "revision": board["revision"],
        "prompt": "prompt",
        "prompt_hash": compute_filter_hash("prompt", "filter"),
        "requested_model": "gpt-5.6-luna",
        "on_ambiguous": "filter",
        "fail_closed": True,
        "sources": [source],
        "criteria": {},
        "title_gate": {"recipe": "new_grad_v1", "mode": "shadow"},
        "published": False,
        "reserved_tokens": 1000,
        "jobs": [
            {
                "id": job_id,
                "url": url,
                "company": "Acme",
                "title": "Principal Engineer",
                "source": source,
                "title_gate_keep": False,
                "title_gate_reason": "experienced_title_signal",
                "sort_at": "2026-09-01T00:00:00+00:00",
            }
        ],
    }
    payload = board_config(payload)
    task_id = make_task("run_managed_board", payload, status="running")

    async def fake_execute(task_id, cfg, snapshot, jobs, hooks, decided=None):
        add_ai_result(
            url,
            "passed",
            check_type="custom",
            prompt_hash=snapshot.prompt_hash,
            model=cfg.model,
        )
        hooks.record_usage(
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}, cfg.model, False
        )
        hooks.complete()

    monkeypatch.setattr(managed_task, "execute_live", fake_execute)
    await managed_task.handle_run_managed_board(task_id, payload)

    assert db.query_one("SELECT managed_board_id, user_id, total_tokens FROM model_calls") == {
        "managed_board_id": board["id"],
        "user_id": None,
        "total_tokens": 12,
    }
    assert db.query_one("SELECT job_id FROM managed_board_jobs") == {"job_id": job_id}


@pytest.mark.asyncio
async def test_new_execution_contract_uses_batch_only_and_prices_batch(monkeypatch):

    monkeypatch.setattr("core.routing.server_key", lambda provider: "test-server-key")
    sponsor = make_user(groups=["jobtracker-admins"])
    source = make_source("managed-batch-source")
    job_id, url = make_ready_job(source=source)
    prompt_hash = compute_filter_hash("prompt", "filter")
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model, on_ambiguous, fail_closed, criteria) "
        "VALUES ('managed-batch', 'Managed batch', %s, 'prompt', %s, "
        "'gpt-5.6-luna', 'filter', true, '{}') RETURNING id, revision",
        (sponsor, prompt_hash),
    )
    payload = {
        "managed_board_id": board["id"],
        "sponsor_user_id": sponsor,
        "revision": board["revision"],
        "prompt": "prompt",
        "prompt_hash": prompt_hash,
        "requested_model": "gpt-5.6-luna",
        "execution_mode": "managed_filter",
        "execution_version": 2,
        "inference_transport": "batch",
        "reasoning_effort": "medium",
        "on_ambiguous": "filter",
        "fail_closed": True,
        "sources": [source],
        "criteria": {},
        "title_gate": {"recipe": "new_grad_v1", "mode": "shadow"},
        "published": False,
        "reserved_tokens": 1000,
        "jobs": [
            {
                "id": job_id,
                "url": url,
                "company": "Acme",
                "title": "Principal Engineer",
                "source": source,
                "title_gate_keep": False,
                "title_gate_reason": "experienced_title_signal",
                "sort_at": "2026-09-01T00:00:00+00:00",
            }
        ],
    }
    payload = board_config(payload)
    task_id = make_task("run_managed_board_batch", payload, status="running")

    async def fake_batch(task_id, cfg, snapshot, jobs, hooks, **kwargs):
        assert kwargs["purpose"] == "managed_board"
        # No cap: a managed board submits like tasks/filtering/personal_runs.py does,
        # which passes none and takes execute_batch's 6000 default.
        # Capping at 120 truncated the JSON, and 14.8% of one board's
        # verdicts were recorded as failed then dropped by fail_closed.
        assert "max_output_tokens" not in kwargs
        assert kwargs["complete_without_submission"] is True
        assert cfg.model == "gpt-5.6-luna"
        hooks.record_usage(
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            cfg.model,
            True,
        )
        add_ai_result(url, "passed", check_type="custom", prompt_hash=prompt_hash, model=cfg.model)
        db.execute(
            "UPDATE tasks SET payload = jsonb_set(payload, '{batch_ids}', '[\"still-running\"]') "
            "WHERE id = %s",
            (task_id,),
        )
        hooks.complete()
        assert db.query_one("SELECT count(*) AS n FROM managed_board_jobs")["n"] == 0
        db.execute(
            "UPDATE tasks SET payload = jsonb_set(payload, '{batch_ids}', '[]') WHERE id = %s",
            (task_id,),
        )
        hooks.complete()

    monkeypatch.setattr(managed_task, "execute_batch", fake_batch)
    monkeypatch.setattr(
        managed_task,
        "execute_live",
        lambda *args, **kwargs: pytest.fail("versioned managed runs must never execute live"),
    )
    await managed_task.handle_run_managed_board_batch(task_id, payload)

    # A batched result's call is booked by the receipt checkpoint
    # (test_model_calls); the consumer's booking adds no second row.
    assert db.query_one("SELECT count(*) AS n FROM model_calls")["n"] == 0
    batched = pricing.estimate_cost_usd("gpt-5.6-luna", 10, 2, batched=True)
    live = pricing.estimate_cost_usd("gpt-5.6-luna", 10, 2, batched=False)
    assert batched is not None and live is not None and batched < live
    assert db.query_one("SELECT job_id FROM managed_board_jobs")["job_id"] == job_id


@pytest.mark.asyncio
async def test_versioned_managed_run_never_falls_back_for_an_unknown_contract():
    payload = {
        "execution_mode": "managed_filter",
        "execution_version": 2,
        "inference_transport": "live",
    }
    with pytest.raises(ValueError, match="unsupported execution contract"):
        await managed_task.handle_run_managed_board_batch(
            make_task("run_managed_board_batch", payload), payload
        )


@pytest.mark.asyncio
async def test_legacy_handler_refuses_versioned_managed_work():
    payload = {
        "execution_mode": "managed_filter",
        "execution_version": 2,
        "inference_transport": "batch",
    }
    with pytest.raises(ValueError, match="requires the batch task kind"):
        await managed_task.handle_run_managed_board(
            make_task("run_managed_board", payload), payload
        )


def test_admission_overlap_includes_legacy_task_kind(client, admin_headers, monkeypatch):
    allow_managed_board_runs(monkeypatch)
    board, _job_id, _url = bootstrapped_board_and_job(client, admin_headers)
    legacy = make_task(
        "run_managed_board",
        {"managed_board_id": board["id"]},
        status="awaiting_batch",
    )

    response = client.post(f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["detail"]["task_id"] == legacy


@pytest.mark.asyncio
async def test_sponsor_filter_reuse_projects_only_exact_machine_results_without_calls(
    client, admin_headers, monkeypatch
):
    source = make_source("personal-source")
    other_source = make_source("person-only-source")
    sponsor = user_id_for_subject("test-admin")
    subscribe(sponsor, source)
    flt = make_filter(sponsor, prompt="backend only", enabled=True)
    included_id, included_url = make_ready_job(source=source)
    rejected_id, rejected_url = make_ready_job(source=source)
    wrong_model_id, wrong_model_url = make_ready_job(source=source)
    person_only_id, _person_only_url = make_ready_job(source=other_source, uploaded_by=sponsor)
    make_board_row(sponsor, person_only_id, status="Saved")
    add_ai_result(
        included_url,
        "passed",
        check_type="custom",
        prompt_hash=flt["prompt_hash"],
        model="gpt-5.6-luna",
    )
    add_ai_result(
        rejected_url,
        "rejected",
        check_type="custom",
        prompt_hash=flt["prompt_hash"],
        model="gpt-5.6-luna",
    )
    add_ai_result(
        wrong_model_url,
        "passed",
        check_type="custom",
        prompt_hash=flt["prompt_hash"],
        model="gpt-5.5",
    )
    monkeypatch.setattr(
        entitlements,
        "load_config",
        lambda user_id, ignore_budget=False: (None, SimpleNamespace(model="gpt-5.6-luna")),
    )
    bootstrap = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert bootstrap.status_code == 200, bootstrap.text
    board = bootstrap.json()["boards"][2]

    queued = client.post(f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers)
    assert queued.status_code == 200, queued.text
    assert queued.json()["reserved_tokens"] == 0
    payload = db.query_one("SELECT payload FROM tasks WHERE id = %s", (queued.json()["task_id"],))[
        "payload"
    ]
    assert payload["execution_mode"] == "sponsor_filter_reuse"
    ids = [job["id"] for job in managed_boards.run_jobs(payload)]
    assert ids == [included_id]
    assert {rejected_id, wrong_model_id, person_only_id}.isdisjoint(ids)

    monkeypatch.setattr(
        managed_task,
        "execute_live",
        lambda *args, **kwargs: pytest.fail("reuse mode must not make model calls"),
    )
    await managed_task.handle_run_managed_board(queued.json()["task_id"], payload)
    assert db.query_one("SELECT job_id FROM managed_board_jobs") == {
        "job_id": included_id,
    }
    assert db.query_one("SELECT count(*) AS n FROM model_calls")["n"] == 0
    cost = client.get(f"/v1/admin/managed-boards/{board['id']}/cost", headers=admin_headers)
    assert cost.json()["calls"] == 0 and cost.json()["total_tokens"] == 0


def test_projection_revision_cas_preserves_previous_projection():
    sponsor = make_user()
    source = make_source()
    old_job = make_job(source=source)
    new_job = make_job(source=source)
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, requested_model) "
        "VALUES ('cas', 'CAS', %s, 'p', %s, 'gpt-5.6-luna') RETURNING id",
        (sponsor, compute_filter_hash("p")),
    )
    assert board is not None
    db.execute(
        "INSERT INTO managed_board_jobs (managed_board_id, job_id, sort_at) VALUES (%s, %s, now())",
        (board["id"], old_job),
    )
    db.execute("UPDATE managed_boards SET revision = 2 WHERE id = %s", (board["id"],))
    with pytest.raises(RuntimeError, match="configuration changed"):
        managed_boards.replace_projection(
            {
                "managed_board_id": board["id"],
                "revision": 1,
                "prompt_hash": compute_filter_hash("p"),
                "requested_model": "gpt-5.6-luna",
                "fail_closed": False,
                "jobs": [{"id": new_job, "sort_at": "2026-09-01T00:00:00+00:00"}],
            },
        )
    assert db.query_one("SELECT job_id FROM managed_board_jobs")["job_id"] == old_job


def test_latest_and_cost_routes_are_board_scoped(client, admin_headers, monkeypatch):
    allow_managed_board_runs(monkeypatch)
    board, _job_id, _url = bootstrapped_board_and_job(client, admin_headers)
    queued = client.post(
        f"/v1/admin/managed-boards/{board['id']}/run", headers=admin_headers
    ).json()
    legacy_id = make_task(
        "run_managed_board",
        {
            "managed_board_id": board["id"],
            "revision": board["revision"],
            "requested_model": "gpt-5.6-luna",
            "reserved_tokens": 0,
        },
        status="done",
    )
    db.execute(
        "INSERT INTO model_calls (managed_board_id, payer, key_source, batched, purpose, model, "
        "prompt_tokens, completion_tokens, total_tokens, cached_tokens, cost_usd) "
        "VALUES (%s, 'managed_board', 'owner', false, 'managed_board', 'gpt-5.6-luna', "
        "20, 5, 25, 0, %s)",
        (board["id"], Decimal("0.012345")),
    )
    latest = client.get(
        f"/v1/admin/managed-boards/{board['id']}/runs/latest", headers=admin_headers
    ).json()["run"]
    assert queued["task_id"] < legacy_id
    assert latest["id"] == legacy_id
    assert latest["snapshot_revision"] == board["revision"]
    cost = client.get(f"/v1/admin/managed-boards/{board['id']}/cost", headers=admin_headers).json()
    assert cost["calls"] == cost["week_calls"] == 1
    assert cost["total_tokens"] == cost["week_tokens"] == 25
    assert cost["cost_usd"] == cost["week_cost_usd"] == 0.012345
