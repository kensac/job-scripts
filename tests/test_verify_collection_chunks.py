"""verify_new writes collected results a chunk at a time.

Per result it cost about thirteen round trips, and 3,381 results took 80
minutes from a remote worker on 2026-12-01. The chunked form must write exactly what
the per-result form writes; the per-result form stays as the fallback for a
chunk that fails, and serves as the oracle here.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import db
from api.ai import verdicts
from core.answers import joint_question_key
from tasks import verify
from tasks.runtime import batching
from tasks.verification import new_postings
from tests.config_support import write_config
from tests.database_reset import reset_to_empty
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.verdicts import make_verdict
from tests.round_trips import counting
from tests.verification_support import published_board_for_source
from tests.verification_support import submitted as submitted

pytestmark = pytest.mark.usefixtures("openai_key")

USAGE = {"input_tokens": 2000, "output_tokens": 100, "total_tokens": 2100}


def _answer(spec, *, closed: bool) -> str:
    verification = {
        "is_closed": closed,
        "closed_reason": "gone" if closed else "open",
        "requires_clearance_or_restrictions": False,
        "clearance_reason": "none",
    }
    boards = (spec.context or {}).get("boards") or []
    if not boards:
        return json.dumps(verification)
    return json.dumps(
        {
            "verification": verification,
            **{joint_question_key(b["board_id"]): {"should_filter": True} for b in boards},
        }
    )


async def _posted(submitted, n: int, name: str):
    """`n` postings a board admits, swept: their board, urls, specs by url
    and the model the sweep asked."""
    # Their pages are alike, and near-copy reuse would ask about one.
    write_config("verify_near_copy_reuse", False)
    source = make_source(name)
    board = published_board_for_source(source)
    urls = [
        make_ready_job(source=source, closed="", clearance="", title=f"Engineer {i}")[1]
        for i in range(n)
    ]
    sweep = make_task("verify_new", {}, status="running")
    await verify.handle_verify_new(sweep, {})
    specs = {spec.custom_id: spec for spec in submitted}
    assert set(specs) == set(urls)
    return board, urls, specs, submitted[0].context["model"]


def _collecting(monkeypatch, results, model) -> None:
    async def collect(*args):
        return results, SimpleNamespace(model=model)

    monkeypatch.setattr(new_postings, "run_batched", collect)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["chunked", "per_result"])
async def test_a_chunk_writes_what_each_result_would(submitted, monkeypatch, mode):
    board, urls, specs, model = await _posted(submitted, 5, "chunk-src")

    task = make_task("verify_new", {"batch_ids": ["b1", "b2"]})
    a, b, c, d, e = urls
    results = [
        make_batch_result(
            task,
            specs[a],
            text=_answer(specs[a], closed=False),
            model=model,
            usage=USAGE,
            batch_id="b1",
        ),
        make_batch_result(
            task,
            specs[b],
            text=_answer(specs[b], closed=True),
            model=model,
            usage=USAGE,
            batch_id="b1",
        ),
        make_batch_result(task, specs[c], error="server_error", model=model, batch_id="b1"),
        make_batch_result(task, specs[d], text="not json", model=model, batch_id="b1"),
        make_batch_result(
            task,
            specs[e],
            text=_answer(specs[e], closed=False),
            model=model,
            usage=USAGE,
            batch_id="b1",
        ),
        # The same posting collected again from a second batch: written once.
        make_batch_result(
            task,
            specs[a],
            text=_answer(specs[a], closed=True),
            model=model,
            usage=USAGE,
            batch_id="b2",
        ),
    ]
    # Settled after submission: closed stands, only clearance is written.
    make_verdict(e, "closed", "passed")

    _collecting(monkeypatch, results, model)
    monkeypatch.setattr(batching, "COLLECT_CHUNK", 4)
    if mode == "per_result":

        def fail(*args):
            raise RuntimeError("chunk refused")

        monkeypatch.setattr(new_postings, "_record_chunk", fail)
    else:

        def per_result(*args):
            raise AssertionError("a chunk writes in one statement, not per verdict")

        monkeypatch.setattr(verdicts, "record_ai_verdict", per_result)

    before = db.query_one("SELECT COALESCE(max(id), 0) AS id FROM ai_queries")["id"]
    await verify.handle_verify_new(task, {})

    rows = db.query(
        "SELECT url, check_type, status, filter_name, total_tokens FROM ledger_rows "
        "WHERE url = ANY(%s) AND id > %s ORDER BY id",
        (urls, before),
    )
    custom = f"managed-board:{board['id']}"
    assert [tuple(r.values()) for r in rows] == [
        (a, "closed", "passed", None, 2100),
        (a, "clearance", "passed", None, 0),
        (a, "custom", "rejected", custom, 0),
        (b, "closed", "rejected", None, 2100),
        (b, "clearance", "passed", None, 0),
        (b, "custom", "rejected", custom, 0),
        (e, "clearance", "passed", None, 2100),
        (e, "custom", "rejected", custom, 0),
    ]
    outcomes = db.query(
        "SELECT custom_id, provider_batch_id, outcome FROM batch_result_receipts "
        "WHERE task_id = %s ORDER BY provider_batch_id, custom_id",
        (task,),
    )
    assert {(r["custom_id"], r["provider_batch_id"]): r["outcome"] for r in outcomes} == {
        (a, "b1"): "written",
        (b, "b1"): "written",
        (c, "b1"): "failed",
        (d, "b1"): "invalid_output",
        (e, "b1"): "written",
        (a, "b2"): "superseded",
    }
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task,))["progress"]
    assert (progress["done"], progress["label"]) == (3, "verified")


async def _round_trips(submitted, monkeypatch, submitting, n: int) -> int:
    # The sweep submits through the fixture's fake; the last run collected
    # through another.
    monkeypatch.setattr(new_postings, "run_batched", submitting)
    reset_to_empty()
    # The reset takes the `submitted` fixture's setting with it.
    write_config("verification_reachability_gate_enabled", True)
    submitted.clear()
    _, urls, specs, model = await _posted(submitted, n, f"timed-{n}")
    task = make_task("verify_new", {"batch_ids": ["timed"]})
    results = [
        make_batch_result(
            task,
            specs[url],
            text=_answer(specs[url], closed=False),
            model=model,
            usage=USAGE,
            batch_id="timed",
        )
        for url in urls
    ]
    _collecting(monkeypatch, results, model)
    with counting(monkeypatch) as counter:
        before = counter.round_trips
        await verify.handle_verify_new(task, {})
        return counter.round_trips - before


@pytest.mark.asyncio
async def test_round_trips_do_not_grow_with_the_results_in_a_chunk(submitted, monkeypatch):
    """Sixteen more results in the chunk cost no more round trips."""
    submitting = new_postings.run_batched
    small = await _round_trips(submitted, monkeypatch, submitting, 4)
    large = await _round_trips(submitted, monkeypatch, submitting, 20)
    # Per result this was ~13 round trips: 16 more results would be ~208 more.
    assert large == small, (small, large)
