"""Derivations store collected results a chunk at a time.

Per result, a derivation's collection was a transaction, a page check and a
store of its own: classify_locations wrote 535 ms a result on a remote worker in the
week to 2026-12-02. The chunked form must store exactly what the per-result
form stores; the per-result form stays as the fallback for a chunk that
fails, and serves as the oracle here.
"""

from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

import pytest
from psycopg.conninfo import conninfo_to_dict

import api.locations
from api import db
from tasks.derivations import locations, sweep
from tasks.runtime import batching
from tests.database_reset import reset_to_empty
from tests.factories import f as f
from tests.test_batch_collection_chunks import LatencyProxy, _through


def _answer(country: str, city: str) -> str:
    return json.dumps({"places": [{"country": country, "region": "", "city": city}]})


def _with_locations(f, texts: list[str]) -> None:
    job = f.make_job()
    db.execute("UPDATE jobs SET locations = %s WHERE id = %s", (texts, job))


def _answering(f, monkeypatch, answers) -> None:
    """Collect each submitted spec with `answers[text]`: a JSON answer, or
    ("error", message). A text answered twice gets a second batch's result."""

    async def collect(task_id, shape, specs):
        results = []
        for spec in specs:
            for i, answer in enumerate(answers[spec.context["text"]]):
                error = answer[1] if isinstance(answer, tuple) else None
                results.append(
                    f.make_batch_result(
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
async def test_a_chunk_stores_what_each_result_would(f, monkeypatch, mode):
    _with_locations(f, ["London", "Pune", "Nowhere", "Garbled", "Toronto"])
    _answering(
        f,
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

    task = f.make_task("classify_locations", status="running")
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
async def test_an_admin_classification_made_meanwhile_is_kept(f, monkeypatch):
    """An administrator classified a string while its batch was out: the
    answer does not overwrite theirs."""
    _with_locations(f, ["Golden", "Novi"])
    _answering(
        f,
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
    task = f.make_task("classify_locations", status="running")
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


async def _timed(f, monkeypatch, n: int, delay: float) -> float:
    reset_to_empty()
    texts = [f"Town {i}" for i in range(n)]
    _with_locations(f, texts)
    _answering(f, monkeypatch, {text: [_answer("US", text)] for text in texts})
    task = f.make_task("classify_locations", status="running")
    target = conninfo_to_dict(os.environ["DATABASE_URL"])
    proxy = LatencyProxy(
        str(target.get("host") or "127.0.0.1"), int(target.get("port") or 5432), delay
    )
    answering = sweep.run_batched
    started = 0.0

    # Submission and its fixtures are not what is timed: collection is.
    async def timed_from_here(task_id, shape, specs):
        nonlocal started
        results = await answering(task_id, shape, specs)
        started = time.monotonic()
        return results

    try:
        monkeypatch.setattr(sweep, "run_batched", timed_from_here)
        with _through(proxy, monkeypatch):
            await locations.LOCATIONS.handle(task, {})
            return time.monotonic() - started
    finally:
        proxy.close()


@pytest.mark.asyncio
async def test_round_trips_do_not_grow_with_the_results_in_a_chunk(f, monkeypatch):
    """Sixteen more results in the chunk may not cost sixteen more round trips."""
    delay = 0.025
    small = await _timed(f, monkeypatch, 4, delay)
    large = await _timed(f, monkeypatch, 20, delay)
    # Per result this was ~6 round trips: 16 more results would be ~2.4 s here.
    assert large - small < 8 * delay, (small, large)
