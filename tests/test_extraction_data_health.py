from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from api import db
from tasks.derivations import compensation as comp
from tasks.derivations import requirements
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_comp, make_ready_job, make_requirements
from tests.factories.tasks import make_task


@pytest.fixture(autouse=True)
def _every_posting_is_demanded(set_config):
    """How pay is read, not who needs it: with the demand gate off every
    verified-open posting is a candidate (api.compensation_candidates)."""
    set_config("compensation_demand_gate_enabled", False)


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (-1, -1, (None, None)),
        (-1, 0, (None, 0)),
        (-1, 5, (None, 5)),
        (5, -1, (5, None)),
        (None, -1, (None, None)),
    ],
)
def test_negative_experience_is_unknown_without_reordering_the_valid_bound(low, high, expected):
    parsed = requirements.RequirementsExtract(has_requirements=True, yoe_min=low, yoe_max=high)
    assert requirements._years(parsed) == expected


@pytest.mark.asyncio
async def test_existing_negative_years_are_reextracted_even_when_the_page_hash_matches(
    monkeypatch, set_config
):
    set_config("requirements_extraction_enabled", True)
    content = "This position requires five years of experience. " * 20
    _, url = make_ready_job(content=content)
    make_requirements(
        url, yoe_min=-1, yoe_max=5, content_hash=hashlib.sha256(content.encode()).hexdigest()
    )

    async def answer(task_id, shape, specs):
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps({"has_requirements": True, "yoe_min": 5}),
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    task_id = make_task("extract_requirements", status="running")
    await requirements.REQUIREMENTS.handle(task_id, {})
    row = db.query_one("SELECT yoe_min, yoe_max FROM job_requirements WHERE url = %s", (url,))
    assert row == {"yoe_min": 5, "yoe_max": None}
    assert (
        db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]["done"]
        == 1
    )

    async def must_not_repeat(*args, **kwargs):
        pytest.fail("A repaired unchanged posting must not be extracted again")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", must_not_repeat)
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await requirements.REQUIREMENTS.handle(make_task("extract_requirements", status="running"), {})


@pytest.mark.asyncio
async def test_legacy_annual_compensation_is_repaired_from_the_cached_posting_once(monkeypatch):
    _, url = make_ready_job(content="Salary is CAD 2000 per week. " * 20)
    make_comp(url, comp_min=2000, comp_max=2000, comp_text="$2000/week")

    async def answer(task_id, shape, specs):
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps(
                    {
                        "has_comp": True,
                        "comp_min": 2000,
                        "comp_max": 2000,
                        "period": "weekly",
                        "currency": "CAD",
                        "basis": "base",
                        "display": "CAD 2000/week",
                    }
                ),
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    task_id = make_task("extract_comp", status="running")
    await comp.PAY.handle(task_id, {})
    row = db.query_one(
        "SELECT comp_min, comp_max, comp_period, comp_currency FROM job_comp WHERE url = %s",
        (url,),
    )
    assert row == {
        "comp_min": 104000,
        "comp_max": 104000,
        "comp_period": "weekly",
        "comp_currency": "CAD",
    }

    async def must_not_repeat(*args, **kwargs):
        pytest.fail("A repaired compensation record must not be extracted again")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", must_not_repeat)
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})


@pytest.mark.asyncio
async def test_a_nonfinite_compensation_answer_does_not_mark_extraction_complete(monkeypatch):
    _, url = make_ready_job()

    async def answer(task_id, shape, specs):
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text='{"has_comp":true,"comp_min":NaN,"period":"yearly","currency":"USD"}',
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    task_id = make_task("extract_comp", status="running")
    await comp.PAY.handle(task_id, {})
    assert db.query_one("SELECT url FROM job_comp WHERE url = %s", (url,)) is None
    assert (
        db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]["done"]
        == 0
    )
