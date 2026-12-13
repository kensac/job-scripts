"""Twins: one company's posting text listed at several places, read once."""

from __future__ import annotations

import pytest

from api import db
from core.near_copy import key
from tasks.verification import new_postings
from tests.config_support import write_config
from tests.factories.jobs import make_fetch, make_ready_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.verdicts import make_verdict
from tests.verification_support import published_board_for_source
from tests.verification_support import submitted as submitted

pytestmark = pytest.mark.usefixtures("openai_key")

BODY = "We are hiring a store associate.\nYou will stock shelves and help customers.\n" * 5


def test_places_and_numbers_do_not_make_a_new_posting():
    a = key("Store Associate", "Store #1234\nAustin, TX\n" + BODY + "Pay: $15.50/hr")
    b = key("Store Associate", "Store #98\nDenver, CO\n" + BODY + "Pay: $17.00/hr")
    assert a == b


def test_the_title_and_the_job_text_do():
    assert key("Store Associate", BODY) != key("Software Engineer", BODY)
    assert key("Store Associate", BODY) != key("Store Associate", BODY + "Requires a CDL.")


async def _sweep() -> None:
    await new_postings.handle_verify_new(make_task("verify_new", {}, status="running"), {})


def _content(url: str, text: str) -> None:
    """The posting's page now reads `text`: a newer fetch, the page every
    reader sees."""
    make_fetch(url, content=text)


@pytest.mark.asyncio
async def test_a_twin_of_a_verified_posting_takes_its_verdicts_and_is_not_asked(submitted):
    source = make_source("near-copy-src")
    board = published_board_for_source(source, slug="near-copy-board")
    twin_id, twin = make_ready_job(source=source, title="Store Associate")
    _content(twin, "Austin, TX\n" + BODY)
    db.execute("UPDATE ai_queries SET reason = 'no closure' WHERE url = %s", (twin,))
    make_verdict(twin, "custom", "rejected", prompt_hash=board["prompt_hash"])
    db.execute(
        "UPDATE ai_queries SET model = 'gpt-6-luna' WHERE url = %s AND check_type = 'custom'",
        (twin,),
    )
    # Keyed when it was verified, as verify_new keys every candidate it reads.
    db.execute(
        "UPDATE jobs SET near_copy_key = %s WHERE id = %s",
        (key("Store Associate", "Austin, TX\n" + BODY), twin_id),
    )
    _, copy = make_ready_job(source=source, title="Store Associate", closed="", clearance="")
    _content(copy, "Denver, CO\n" + BODY)

    await _sweep()

    assert copy not in [spec.custom_id for spec in submitted]
    rows = db.query(
        "SELECT check_type, status, config_name, prompt_hash, model FROM ai_queries "
        "WHERE url = %s ORDER BY check_type",
        (copy,),
    )
    assert [(r["check_type"], r["status"], r["config_name"]) for r in rows] == [
        ("clearance", "passed", "verify-near-copy"),
        ("closed", "passed", "verify-near-copy"),
        ("custom", "rejected", "verify-near-copy"),
    ]
    assert rows[2]["prompt_hash"] == board["prompt_hash"] and rows[2]["model"] == "gpt-6-luna"


@pytest.mark.asyncio
async def test_twins_in_one_sweep_are_read_once(submitted):
    source = make_source("near-copy-src-2")
    published_board_for_source(source, slug="near-copy-board-2")
    _, a = make_ready_job(source=source, title="Store Associate", closed="", clearance="")
    _, b = make_ready_job(source=source, title="Store Associate", closed="", clearance="")
    _content(a, "Austin, TX\n" + BODY)
    _content(b, "Denver, CO\n" + BODY)

    await _sweep()

    assert len([s for s in submitted if s.custom_id in (a, b)]) == 1


@pytest.mark.asyncio
async def test_switched_off_reads_every_twin(submitted):
    source = make_source("near-copy-src-3")
    published_board_for_source(source, slug="near-copy-board-3")
    _, a = make_ready_job(source=source, title="Store Associate", closed="", clearance="")
    _, b = make_ready_job(source=source, title="Store Associate", closed="", clearance="")
    _content(a, "Austin, TX\n" + BODY)
    _content(b, "Denver, CO\n" + BODY)
    write_config("verify_near_copy_reuse", False)

    await _sweep()

    assert {s.custom_id for s in submitted} >= {a, b}
