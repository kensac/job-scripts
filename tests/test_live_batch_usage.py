from types import SimpleNamespace

import pytest

from api import db, model_choice
from api.ai import live_calls
from api.apply import writes as application_writes
from api.budget import entitlements
from core import pricing
from core.verdicts.instructions import hydrate
from tasks import application
from tasks.filtering import personal_runs as filters
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_fetch, make_job
from tests.factories.tasks import filter_config, make_task
from tests.factories.users import make_filter, make_user
from tests.factories.verdicts import make_verdict
from tests.ledger_support import ledger_input
from tests.resume_support import seed_text_resume

MODEL = "gpt-5-mini"
RAW_USAGE = {
    "input_tokens": 1000,
    "output_tokens": 100,
    "total_tokens": 1100,
    "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 500},
    "output_tokens_details": {"reasoning_tokens": 30},
}


def _config(batched: bool) -> model_choice.AIConfig:
    return model_choice.AIConfig(
        provider="openai", api_key="test", key_source="owner" if batched else "byo", model=MODEL
    )


def _job_with_page() -> dict:
    job_id = make_job()
    job = db.query_one("SELECT id, url, company, title FROM jobs WHERE id = %s", (job_id,))
    assert job is not None
    make_verdict(job["url"], "closed")
    make_fetch(job["url"], content="Build useful software.")
    return job


def _answer_live(monkeypatch, outcome: str, success: str) -> str | None:
    """Patch the live call to reply per the outcome; return the reply text."""
    text = {"success": success, "empty": None, "invalid": "invalid json"}[outcome]

    async def parsed_live(cfg, instructions, input_text, response_model):
        parsed = response_model.model_validate_json(text) if outcome == "success" else None
        return parsed, {
            "prompt_tokens": 1000,
            "completion_tokens": 100,
            "total_tokens": 1100,
            "cached_tokens": 400,
            "cache_write_tokens": 500,
            "reasoning_tokens": 30,
        }

    monkeypatch.setattr(live_calls, "parse", parsed_live)
    return text


def _one_priced_call(uid: int, batched: bool) -> dict:
    ledger = db.query("SELECT * FROM model_calls WHERE user_id = %s", (uid,))
    assert len(ledger) == 1
    row = ledger[0]
    assert row["batched"] is batched
    assert row["cached_tokens"] == 400
    assert row["cache_write_tokens"] == 500
    assert row["total_tokens"] == 1100
    assert row["cost_usd"] == pricing.estimate_cost_usd(
        MODEL,
        1000,
        100,
        cached_tokens=400,
        cache_write_tokens=500,
        batched=batched,
    )
    return row


@pytest.mark.asyncio
@pytest.mark.parametrize("batched", [True, False], ids=["batch", "live"])
@pytest.mark.parametrize("outcome", ["success", "empty", "invalid"])
async def test_every_consumed_filter_result_records_transport_and_cached_usage(
    monkeypatch, outcome, batched
):
    uid = make_user()
    cfg = _config(batched)
    ent = entitlements.Entitlement(True, None, 0, False, [])
    job = _job_with_page()
    text = _answer_live(monkeypatch, outcome, '{"should_filter": false}')
    flt = make_filter(uid, on_ambiguous="keep")
    payload = {
        "user_id": uid,
        "config_id": filter_config(flt),
        "jobs": [job],
        "parent_id": None,
    }
    task_id = make_task("run_filter_batch_chunk", payload, status="running")
    monkeypatch.setattr(filters, "load_config", lambda *args: (ent, cfg))

    async def submitted(*args, **_kwargs):
        return [make_batch_result(task_id, args[1][0], text=text, usage=RAW_USAGE, model=MODEL)]

    monkeypatch.setattr(filters, "submit_or_collect", submitted)
    if batched:
        await filters.handle_run_filter_batch_chunk(task_id, payload)
    else:
        await filters._run_live(task_id, uid, ent, cfg, flt, [job])

    row = _one_priced_call(uid, batched)
    verdict = db.query_one("SELECT * FROM ledger_rows WHERE check_type = 'custom'")
    assert verdict["status"] == ("passed" if outcome == "success" else "failed")
    if outcome == "success":
        assert verdict["reason"] is None
    assert verdict["total_tokens"] == 1100
    assert verdict["cached_tokens"] == 400
    assert verdict["cost_usd"] == row["cost_usd"]
    assert verdict["filter_name"] == f"user{uid}:{flt['name']}"
    assert hydrate([verdict])[0]["instructions"]
    assert ledger_input(verdict["id"]) == (
        "Company: Acme\nJob Title: Engineer\n\nJob Content:\nBuild useful software."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("batched", [True, False], ids=["batch", "live"])
@pytest.mark.parametrize("outcome", ["success", "empty", "invalid"])
async def test_every_consumed_application_result_records_transport_and_cached_usage(
    monkeypatch, outcome, batched
):
    uid = make_user()
    cfg = _config(batched)
    ent = entitlements.Entitlement(True, None, 0, False, [])
    job = _job_with_page()
    text = _answer_live(monkeypatch, outcome, '{"answer": "Fits."}')
    seed_text_resume(uid, "main", "Python")
    application_writes.ensure_answer_rows(uid, job["id"], [{"key": "why", "label": "Why us?"}])
    task_id = make_task("application_draft", {"user_id": uid}, status="running")
    monkeypatch.setattr(application, "load_config", lambda *args: (ent, cfg))

    async def drafted(*args, **kwargs):
        return [
            make_batch_result(task_id, args[2][0], text=text, usage=RAW_USAGE, model=MODEL)
        ], SimpleNamespace(model=MODEL)

    monkeypatch.setattr(application, "run_batched", drafted)
    await application.draft_rows(
        task_id, uid, [{**job, "job_id": job["id"], "key": "why", "question": "Why us?"}]
    )

    _one_priced_call(uid, batched)
