"""Derivations store collected results a chunk at a time.

Per result, a derivation's collection was a transaction, a page check and a
store of its own: classify_locations wrote 535 ms a result on a remote worker in the
week to 2026-12-02. The chunked form must store exactly what the per-result
form stores; the per-result form stays as the fallback for a chunk that
fails, and serves as the oracle here.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import api.locations
from api import db
from tasks.derivations import locations, sweep
from tasks.runtime import batching
from tests.database_reset import reset_to_empty
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_job
from tests.factories.tasks import make_task
from tests.round_trips import counting


def _answer(country: str, city: str) -> str:
    return json.dumps({"places": [{"country": country, "region": "", "city": city}]})


def _with_locations(texts: list[str]) -> None:
    job = make_job()
    db.execute("UPDATE jobs SET locations = %s WHERE id = %s", (texts, job))


def _answering(monkeypatch, answers) -> None:
    """Collect each submitted spec with `answers[text]`: a JSON answer, or
    ("error", message). A text answered twice gets a second batch's result."""

    async def collect(task_id, shape, specs):
        results = []
        for spec in specs:
            for i, answer in enumerate(answers[spec.context["text"]]):
                error = answer[1] if isinstance(answer, tuple) else None
                results.append(
                    make_batch_result(
                        task_id,
                        spec,
                        model="test-model",
                        text=None if error else answer,
                        error=error,
                        batch_id=f"b{i}",
                    )
                )
        return results, SimpleNamespace(model="test-model")

    monkeypatch.setattr(sweep, "run_batched", collect)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["chunked", "per_result"])
async def test_a_chunk_stores_what_each_result_would(monkeypatch, mode):
    _with_locations(["London", "Pune", "Nowhere", "Garbled", "Toronto"])
    _answering(
        monkeypatch,
        {
            "London": [_answer("GB", "London")],
            "Pune": [_answer("IN", "Pune")],
            "Nowhere": [("error", "server_error")],
            "Garbled": ["not json"],
            # Answered twice: the later answer stands, both are written.
            "Toronto": [_answer("US", "Toronto"), _answer("CA", "Toronto")],
        },
    )
    monkeypatch.setattr(batching, "COLLECT_CHUNK", 3)
    if mode == "per_result":

        def refuse(*args):
            raise RuntimeError("chunk refused")

        monkeypatch.setattr(sweep, "_record_chunk", refuse)
    else:

        def per_result(*args, **kwargs):
            raise AssertionError("a chunk stores in one statement, not per result")

        monkeypatch.setattr(api.locations, "store", per_result)
        monkeypatch.setattr(locations, "store", per_result)

    task = make_task("classify_locations", status="running")
    await locations.LOCATIONS.handle(task, {})

    stored = {
        r["text"]: (r["country"], r["city"])
        for r in db.query("SELECT text, country, city FROM locations ORDER BY text")
    }
    assert stored == {
        "London": ("GB", "London"),
        "Pune": ("IN", "Pune"),
        "Toronto": ("CA", "Toronto"),
    }
    outcomes = sorted(
        (r["outcome"], r["provider_batch_id"])
        for r in db.query(
            "SELECT outcome, provider_batch_id FROM batch_result_receipts WHERE task_id = %s",
            (task,),
        )
    )
    assert outcomes == [
        ("failed", "b0"),
        ("invalid_output", "b0"),
        ("written", "b0"),
        ("written", "b0"),
        ("written", "b0"),
        ("written", "b1"),
    ]


@pytest.mark.asyncio
async def test_an_admin_classification_made_meanwhile_is_kept(monkeypatch):
    """An administrator classified a string while its batch was out: the
    answer does not overwrite theirs."""
    _with_locations(["Golden", "Novi"])
    _answering(
        monkeypatch,
        {"Golden": [_answer("CA", "Golden")], "Novi": [_answer("US", "Novi")]},
    )
    answering = sweep.run_batched

    async def admin_meanwhile(task_id, shape, specs):
        results = await answering(task_id, shape, specs)
        db.execute(
            "INSERT INTO locations (text, country, city, places, model) "
            "VALUES ('Golden', 'US', 'Golden', '[]', 'admin')"
        )
        return results

    monkeypatch.setattr(sweep, "run_batched", admin_meanwhile)
    task = make_task("classify_locations", status="running")
    await locations.LOCATIONS.handle(task, {})

    rows = {
        r["text"]: (r["country"], r["model"])
        for r in db.query("SELECT text, country, model FROM locations")
    }
    assert rows == {"Golden": ("US", "admin"), "Novi": ("US", "test-model")}
    outcomes = sorted(
        r["outcome"]
        for r in db.query("SELECT outcome FROM batch_result_receipts WHERE task_id = %s", (task,))
    )
    assert outcomes == ["superseded", "written"]


async def _round_trips(monkeypatch, n: int) -> int:
    reset_to_empty()
    texts = [f"Town {i}" for i in range(n)]
    _with_locations(texts)
    _answering(monkeypatch, {text: [_answer("US", text)] for text in texts})
    task = make_task("classify_locations", status="running")
    answering = sweep.run_batched

    with counting(monkeypatch) as counter:
        before = 0

        # Submission and its fixtures are not what is counted: collection is.
        async def counted_from_here(task_id, shape, specs):
            nonlocal before
            results = await answering(task_id, shape, specs)
            before = counter.round_trips
            return results

        monkeypatch.setattr(sweep, "run_batched", counted_from_here)
        await locations.LOCATIONS.handle(task, {})
        return counter.round_trips - before


@pytest.mark.asyncio
async def test_round_trips_do_not_grow_with_the_results_in_a_chunk(monkeypatch):
    """Sixteen more results in the chunk cost no more round trips."""
    small = await _round_trips(monkeypatch, 4)
    large = await _round_trips(monkeypatch, 20)
    # Per result this was ~6 round trips: 16 more results would be ~96 more.
    assert large == small, (small, large)
