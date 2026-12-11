"""Pay is a derived fact in job_comp: written by the comp derivation with the
hash of the text it read, and not paid for again when a re-fetch changed
nothing."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from api import db
from core.derivations.compensation import COMP_INPUT_CHARS
from tasks.derivations import compensation as comp
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_fetch, make_ready_job
from tests.factories.tasks import make_task

# Multibyte text past the cut, so a hash of bytes or of the whole page would
# differ from the hash of the characters the model read.


CONTENT = "Salaire 120 000 € par année, équipe à Montréal. " * 500


@pytest.fixture(autouse=True)
def _every_posting_is_demanded(set_config):
    """How pay is read, not who needs it: with the demand gate off every
    verified-open posting is a candidate (api.compensation_candidates)."""
    set_config("compensation_demand_gate_enabled", False)


def _answering(asked: list):
    async def answer(task_id, shape, specs):
        asked.extend(specs)
        return [
            make_batch_result(
                task_id,
                spec,
                model="test-model",
                text=json.dumps(
                    {"has_comp": True, "comp_min": 120000, "period": "yearly", "currency": "EUR"}
                ),
            )
            for spec in specs
        ], SimpleNamespace(model="test-model")

    return answer


async def _run() -> None:
    db.execute("UPDATE tasks SET status = 'done' WHERE status <> 'done'")
    await comp.PAY.handle(make_task("extract_comp", status="running"), {})


@pytest.mark.asyncio
async def test_the_sweep_records_the_hash_of_what_was_read(monkeypatch):
    _, url = make_ready_job(content=CONTENT)
    asked: list = []
    monkeypatch.setattr("tasks.derivations.sweep.run_batched", _answering(asked))
    await _run()

    row = db.query_one(
        "SELECT comp_min, comp_currency, model, content_hash FROM job_comp WHERE url = %s", (url,)
    )
    assert row == {
        "comp_min": 120000,
        "comp_currency": "EUR",
        "model": "test-model",
        "content_hash": hashlib.sha256(CONTENT[:COMP_INPUT_CHARS].encode("utf-8")).hexdigest(),
    }


@pytest.mark.asyncio
async def test_an_unchanged_refetch_is_restamped_and_a_changed_one_is_read_again(monkeypatch):
    _, url = make_ready_job(content=CONTENT)
    asked: list = []
    monkeypatch.setattr("tasks.derivations.sweep.run_batched", _answering(asked))
    await _run()
    assert len(asked) == 1

    # Same text up to the cut: the answer is kept and points at the new fetch.
    fetched = make_fetch(url, content=CONTENT + "a footer the model never read")
    await _run()
    assert len(asked) == 1
    stored = db.query_one("SELECT content_row_id FROM job_comp WHERE url = %s", (url,))
    assert stored["content_row_id"] == fetched

    make_fetch(url, content="Salary USD 90,000 a year. " * 40)
    await _run()
    assert len(asked) == 2
