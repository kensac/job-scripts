"""An answer read off a page that is not the posting is no evidence about it
(migration 835b21f59b79), and a fetch that brought back such a page brought
back no posting text."""

from __future__ import annotations

import asyncio

from api import db
from api.ai import verdicts
from core import latest_posting_checks, page_fetches, verdict_reads
from tasks import page_text_judging
from tests.factories.jobs import make_job
from tests.factories.tasks import make_task
from tests.factories.verdicts import make_verdict
from tests.payload_store_support import objects as objects

NOTICE = (
    "English\nWorkday is currently unavailable.\nWe are experiencing a service interruption.\n"
    "Your service will be restored as quickly as possible. " * 4
)


def _notice_for(title: str) -> tuple[str, int]:
    url = f"https://jobs.test/{title}"
    make_job(url=url, title=title)
    return url, page_fetches.record(url, "passed", "scraped", NOTICE)


def _latest(url: str, check: str, prompt_hash: str | None = None) -> str | None:
    sql = verdict_reads.latest("%s", check, prompt_hash=None if prompt_hash is None else "%s")
    params = (url,) if prompt_hash is None else (url, prompt_hash)
    row = db.query_one(f"SELECT ({sql}) AS status", params)
    return row["status"] if row else None


def test_answers_read_off_a_rejected_page_do_not_count(objects):
    _notice_for("Paralegal")
    url, notice = _notice_for("Software Engineer")
    assert notice in page_fetches.rejected([notice])

    make_verdict(url, "custom", "rejected", prompt_hash="p", page_fetch_id=notice)
    make_verdict(url, "clearance", "passed", page_fetch_id=notice)
    make_verdict(url, "closed", "passed", page_fetch_id=notice)
    assert _latest(url, "custom", "p") is None
    assert _latest(url, "clearance") is None
    assert _latest(url, "closed") is None


def test_a_closure_read_off_a_rejected_page_still_counts(objects):
    _notice_for("Paralegal")
    url, notice = _notice_for("Software Engineer")
    make_verdict(url, "closed", "rejected", page_fetch_id=notice)
    assert _latest(url, "closed") == "rejected"


def test_a_page_rejected_later_takes_its_answers_with_it(objects):
    early, first = _notice_for("Paralegal")
    make_verdict(early, "clearance", "passed", page_fetch_id=first)
    latest_posting_checks.fold(everything=True)
    assert _latest(early, "clearance") == "passed"

    _notice_for("Software Engineer")
    task_id = make_task(page_text_judging.KIND, status="running")
    asyncio.run(page_text_judging.handle_judge_page_texts(task_id, {}))

    assert _latest(early, "clearance") is None
    # The projection is marked to fold again, so no reader sees the old answer.
    assert (
        db.query_one("SELECT 1 FROM latest_posting_checks_dirty WHERE url = %s", (early,))
        is not None
    )


def test_a_page_that_is_not_the_posting_is_not_its_content(objects):
    _notice_for("Paralegal")
    url = "https://jobs.test/Software Engineer"
    make_job(url=url, title="Software Engineer")
    notice = page_fetches.record(url, "passed", "scraped", NOTICE)
    page = asyncio.run(verdicts._page(notice, NOTICE))
    assert not page.own
