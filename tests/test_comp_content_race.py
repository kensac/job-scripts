import json
from types import SimpleNamespace

import pytest

from api import db
from tasks import rescrape
from tasks.derivations import compensation as comp
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_comp, make_fetch, make_ready_job
from tests.factories.tasks import make_task


@pytest.fixture(autouse=True)
def _every_posting_is_demanded(set_config):
    """How pay is read, not who needs it: with the demand gate off every
    verified-open posting is a candidate (api.compensation_candidates)."""
    set_config("compensation_demand_gate_enabled", False)


@pytest.mark.asyncio
async def test_content_committed_after_guard_does_not_leave_stale_comp_complete(monkeypatch):
    _, url = make_ready_job(content="Salary USD 100000 yearly. " * 20)
    old_guard = rescrape.current_contents

    def guard_then_concurrent_scrape(pairs):
        current = old_guard(pairs)
        if current:
            # A separate thread has no receipt transaction ContextVar, so this
            # commits through an independent database connection.
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor() as pool:
                pool.submit(make_fetch, url, content="Salary USD 200000 yearly. " * 20).result()
        return current

    async def answer(task_id, shape, specs):
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps(
                    {"has_comp": True, "comp_min": 100000, "period": "yearly", "currency": "USD"}
                ),
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    monkeypatch.setattr(rescrape, "current_contents", guard_then_concurrent_scrape)
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert db.query_one("SELECT comp_min FROM job_comp WHERE url = %s", (url,)) is None


@pytest.mark.asyncio
async def test_known_compensation_source_changes_are_selected_again(monkeypatch):
    _, url = make_ready_job(content="Salary USD 100000 yearly. " * 20)
    requested = []

    async def answer(task_id, shape, specs):
        requested.extend(specs)
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps(
                    {
                        "has_comp": True,
                        "comp_min": 200000 if "200000" in spec.input else 100000,
                        "period": "yearly",
                        "currency": "USD",
                    }
                ),
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert len(requested) == 1
    make_fetch(url, content="Salary USD 200000 yearly. " * 20)
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert len(requested) == 2
    assert (
        db.query_one("SELECT comp_min FROM job_comp WHERE url = %s", (url,))["comp_min"] == 200000
    )
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert len(requested) == 2


@pytest.mark.asyncio
async def test_unknown_legacy_source_does_not_trigger_bulk_reextraction(monkeypatch):
    _, url = make_ready_job()
    make_comp(url, comp_min=100000, comp_period="yearly")
    make_fetch(url, content="New posting content " * 20)

    async def unexpected(*args):
        pytest.fail("Unknown legacy source must not trigger extraction")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", unexpected)
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})


@pytest.mark.asyncio
async def test_an_unchanged_rescrape_is_restamped_by_the_comp_derivation_not_paid_for(monkeypatch):
    text = "Salary USD 100000 yearly. " * 20
    _, url = make_ready_job(content=text)
    requested = []

    async def answer(task_id, shape, specs):
        requested.extend(specs)
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps(
                    {"has_comp": True, "comp_min": 100000, "period": "yearly", "currency": "USD"}
                ),
                error=None,
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    def stamped() -> int:
        return db.query_one("SELECT content_row_id FROM job_comp WHERE url = %s", (url,))[
            "content_row_id"
        ]

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", answer)
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert len(requested) == 1
    first = stamped()

    # The same text again under a newer content row: a candidate by its id,
    # re-stamped onto the new row rather than read again.
    make_fetch(url, content=text)
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})
    assert len(requested) == 1
    assert stamped() != first
    assert not comp._select(10, {})
