"""Boards asked inside the new-posting verification request.

Every board reviews the posting text verification has just read, so the sweep
asks their questions in the same request and the boards' runs reuse the
verdicts instead of paying for the text again.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import db
from core import page_fetches
from core.answers import (
    _INPUT_NOTE,
    _VERIFY_INSTRUCTIONS,
    VERIFICATION_REQUEST,
    joint_question_key,
    joint_verification,
)
from core.verdicts.ledger import decided_custom_urls
from tasks.verification import new_postings, questions
from tests.config_support import write_config
from tests.factories.answers import answer_pointers
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_board_row, make_user
from tests.factories.verdicts import make_verdict
from tests.verification_support import BOARD_PROMPT, published_board_for_source
from tests.verification_support import submitted as submitted

pytestmark = pytest.mark.usefixtures("openai_key")


async def _sweep() -> None:
    task_id = make_task("verify_new", {}, status="running")
    await new_postings.handle_verify_new(task_id, {})


@pytest.mark.asyncio
async def test_a_board_that_admits_the_posting_is_asked_in_the_same_request(submitted):
    source = make_source("joint-src")
    board = published_board_for_source(source)
    _, url = make_ready_job(source=source, closed="", clearance="")

    await _sweep()

    [spec] = submitted
    assert spec.custom_id == url
    assert joint_question_key(board["id"]) in spec.schema["properties"]
    assert [b["prompt_hash"] for b in spec.context["boards"]] == [board["prompt_hash"]]
    assert BOARD_PROMPT in spec.instructions
    assert spec.input.startswith("Company: ")


@pytest.mark.asyncio
async def test_a_posting_no_board_admits_keeps_the_plain_request(submitted):
    source = make_source("joint-src-plain")
    published_board_for_source(make_source("another-src"))
    job_id, url = make_ready_job(source=source, closed="", clearance="")
    make_board_row(make_user(), job_id)

    await _sweep()

    [spec] = submitted
    content = page_fetches.get_content(url)
    plain = questions._verification_spec(url, content)
    assert (spec.instructions, spec.input, spec.schema) == (
        plain.instructions,
        plain.input,
        plain.schema,
    )
    assert "boards" not in spec.context


@pytest.mark.asyncio
async def test_switched_off_asks_no_board(submitted):
    source = make_source("joint-src-off")
    published_board_for_source(source)
    make_ready_job(source=source, closed="", clearance="")
    write_config("verify_answers_board_questions", False)

    await _sweep()

    assert "boards" not in submitted[0].context


@pytest.mark.asyncio
async def test_enforced_title_gate_and_decided_postings_are_not_asked(submitted):
    source = make_source("joint-src-gated")
    gated = published_board_for_source(
        source, title_gate={"recipe": "internship_v1", "mode": "enforce"}
    )
    make_ready_job(source=source, closed="", clearance="", title="Senior Staff Engineer")
    _, decided_url = make_ready_job(
        source=source, closed="", clearance="", title="Software Engineering Intern"
    )
    make_verdict(decided_url, "custom", "passed", prompt_hash=gated["prompt_hash"])
    db.execute(
        "UPDATE ai_queries SET model = 'gpt-6-luna' WHERE url = %s AND check_type = 'custom'",
        (decided_url,),
    )

    await _sweep()

    assert all("boards" not in spec.context for spec in submitted)


async def _collect(monkeypatch, spec, *, model: str):
    answer = {
        "verification": {
            "is_closed": False,
            "closed_reason": "open",
            "requires_clearance_or_restrictions": False,
            "clearance_reason": "none",
        },
        **{
            joint_question_key(b["board_id"]): {"should_filter": False}
            for b in spec.context["boards"]
        },
    }
    task = make_task("verify_new", {"batch_ids": ["joint-batch"]})
    result = make_batch_result(
        task,
        spec,
        text=json.dumps(answer),
        model=model,
        usage={"input_tokens": 2000, "output_tokens": 100, "total_tokens": 2100},
        batch_id="joint-batch",
    )

    async def collect(*args):
        return [result], SimpleNamespace(model=model)

    monkeypatch.setattr(new_postings, "run_batched", collect)
    await new_postings.handle_verify_new(task, {})


@pytest.mark.asyncio
async def test_collection_writes_the_board_verdict_the_board_run_then_reuses(
    submitted, monkeypatch
):
    source = make_source("joint-src-collect")
    board = published_board_for_source(source)
    _, url = make_ready_job(source=source, closed="", clearance="")
    await _sweep()
    [spec] = submitted

    await _collect(monkeypatch, spec, model=spec.context["model"])

    rows = db.query(
        "SELECT l.check_type, l.status, l.prompt_hash, l.filter_name, l.total_tokens, "
        "q.request_sha256 FROM ledger_rows l JOIN ai_queries q USING (id) "
        "WHERE l.url = %s ORDER BY id",
        (url,),
    )
    assert [(r["check_type"], r["status"]) for r in rows] == [
        ("closed", "passed"),
        ("clearance", "passed"),
        ("custom", "passed"),
    ]
    assert rows[2]["prompt_hash"] == board["prompt_hash"]
    assert rows[2]["filter_name"] == f"managed-board:{board['id']}"
    assert [r["total_tokens"] for r in rows] == [2100, 0, 0], "one call, booked once"
    assert rows[0]["request_sha256"] == spec.context["verify_question"]
    assert decided_custom_urls([url], board["prompt_hash"], model=spec.context["model"]) == {url}
    # Each answer points at the page it judged and the one call that paid
    # for all three; the board's input rebuilds from that page byte for byte.
    fetch = db.query_one("SELECT id FROM page_texts WHERE url = %s", (url,))["id"]
    pointers = answer_pointers(url)
    assert [p["page_fetch_id"] for p in pointers] == [fetch] * 3
    [call] = {p["model_call_id"] for p in pointers}
    assert call is not None and pointers[0]["call_tokens"] == 2100
    assert pointers[2]["rebuilt"] == spec.input


@pytest.mark.asyncio
async def test_a_different_answering_model_writes_no_board_verdict(submitted, monkeypatch):
    source = make_source("joint-src-model")
    published_board_for_source(source)
    _, url = make_ready_job(source=source, closed="", clearance="")
    await _sweep()

    await _collect(monkeypatch, submitted[0], model="some-other-model")

    checks = {
        r["check_type"]
        for r in db.query("SELECT check_type FROM ai_queries WHERE url = %s", (url,))
    }
    assert checks == {"closed", "clearance"}


def test_the_joint_request_asks_for_reasons_only_on_a_flagged_axis():
    instructions, _ = joint_verification({1: "criteria"})
    assert "When that axis is false, an empty string." in instructions
    assert "When that axis is false" not in _VERIFY_INSTRUCTIONS, "the plain request is unchanged"


def test_the_joint_request_describes_its_input_ahead_of_the_questions():
    instructions, _ = joint_verification({1: "criteria"})
    assert instructions.index(_INPUT_NOTE) < instructions.index('<question name="verification">')
    assert _INPUT_NOTE not in VERIFICATION_REQUEST.instructions, "the plain request is unchanged"
