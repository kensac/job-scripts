import hashlib
import json
from types import SimpleNamespace

import pytest

from api import db
from core.batch.specs import BatchSpec
from tasks import runtime
from tasks.derivations import compensation as comp
from tasks.derivations import requirements
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.tasks import make_task


def test_requirements_and_skills_rollback_with_the_consuming_transaction():
    _, url = make_ready_job()
    with pytest.raises(RuntimeError, match="consumer interrupted"), db.transaction():
        requirements._store(
            url,
            requirements.RequirementsExtract(has_requirements=True, skills_required=["Python"]),
            "submitted-hash",
            None,
        )
        raise RuntimeError("consumer interrupted")
    assert db.query_one("SELECT 1 FROM job_requirements WHERE url = %s", (url,)) is None
    assert db.query_one("SELECT 1 FROM job_skills WHERE url = %s", (url,)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("family", ["comp", "requirements"])
@pytest.mark.parametrize("changed", [False, True])
async def test_saved_extraction_result_collects_without_new_candidates(
    monkeypatch, family, changed
):
    content = (
        "The role requires five years of Python experience and pays USD 100000 per year. " * 20
    )
    job_id, url = make_ready_job(content=content)
    content_row = db.query_one(
        "SELECT id FROM page_texts WHERE url = %s ORDER BY id DESC LIMIT 1",
        (url,),
    )["id"]
    task_id = make_task(f"extract_{family}", status="running")
    context = {
        "job_id": job_id,
        "content_row_id": content_row,
        "content_hash": hashlib.sha256(content.encode()).hexdigest(),
    }
    spec = BatchSpec(url, "submitted instructions", content, "Extraction", {}, context=context)
    text = (
        {"has_comp": True, "comp_min": 100000, "period": "yearly", "currency": "USD"}
        if family == "comp"
        else {"has_requirements": True, "yoe_min": 5, "skills_required": ["Python"]}
    )
    result = make_batch_result(task_id, spec, text=json.dumps(text), model="submitted-model")
    db.execute("UPDATE jobs SET active = false WHERE id = %s", (job_id,))
    if changed:
        db.execute(
            "INSERT INTO page_fetches (url, status, method, content) VALUES (%s, 'passed', 'scraped', %s)",
            (url, "Completely changed posting, no old requirements apply. " * 30),
        )
    module = comp.PAY if family == "comp" else requirements.REQUIREMENTS
    called = []

    async def collect(tid, shape, specs):
        assert tid == task_id and specs == []
        called.append(tid)
        return [result], SimpleNamespace(model="submitted-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", collect)
    await module.handle(task_id, {})
    assert called == [task_id]
    if family == "comp":
        row = db.query_one("SELECT comp_min FROM job_comp WHERE url = %s", (url,))
        assert row == (None if changed else {"comp_min": 100000})
    else:
        row = db.query_one(
            "SELECT yoe_min, model, content_row_id FROM job_requirements WHERE url = %s", (url,)
        )
        expected = (
            None
            if changed
            else {"yoe_min": 5, "model": "submitted-model", "content_row_id": content_row}
        )
        assert row == expected

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", runtime.run_batched)
    await module.handle(task_id, {})
    progress = db.query_one("SELECT progress FROM tasks WHERE id=%s", (task_id,))["progress"]
    assert progress["done"] == (0 if changed else 1)
    assert progress["total"] == 1
