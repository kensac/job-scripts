"""Backfill for postings that were never scraped.

A job with no cached page is invisible to every check, so this is what makes
the rest of the sweeps reach it.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from api import db, page_refresh, prompt_screens, verification_candidates
from api.config_keys.fetching import CONTENT_BACKFILL_PER_CYCLE
from core import catalog, page_fetches, screening
from core.page_fetches import MIN_CONTENT_CHARS
from core.payloads import listings
from core.payloads.objects import BundleCache, PayloadUnavailable
from core.reach import SUBSCRIBED_SOURCE
from core.verdicts import reads
from tasks.board import fetch_retry_interval
from tasks.runtime import SCRAPE_CONCURRENCY, AdaptiveLimiter, cancelled, set_progress

logger = logging.getLogger(__name__)


def _backlog(cap: int) -> list[dict[str, Any]]:
    """Up to `cap` available postings with no page text, freshest first,
    leaving out those fetched within the retry window, parked after empty
    fetches, or reported gone by their board."""
    return db.query(
        f"""
        SELECT j.url, j.company, j.title FROM jobs j
        WHERE {catalog.IS_AVAILABLE.format(job="j")}
          -- A source only a published board reads has no subscriber, and
          -- its postings undated on the listing are never fetched at ingest
          -- (tasks.ingest). Without this their pages were never stored, so
          -- they were never verified and never reached the board: 1,414 of
          -- 2,099 recent postings on board-only Workday sources (2026-11-01).
          AND ({SUBSCRIBED_SOURCE.format(source="j.source")}
               OR {verification_candidates.BOARD_READS})
          AND NOT EXISTS (
            SELECT 1 FROM page_texts q WHERE q.url = j.url
              AND q.chars > {MIN_CONTENT_CHARS})
          -- Any attempt waits out the base window, including one that
          -- stored too little text to count above; without this the backlog
          -- was the same dead postings every cycle.
          AND NOT EXISTS (
            SELECT 1 FROM page_fetches q WHERE q.url = j.url
              AND q.created_at > now() - %(retry)s::interval)
          -- A run of empty fetches waits longer each time, then stops.
          AND NOT {page_refresh.fetch_parked_sql("j.url")}
          -- A posting its board reports gone has no page to fetch. That
          -- result is recorded as a closed verdict, not a content row, so
          -- the window above never saw it: 40 gone postings were re-fetched
          -- and re-verdicted every hour, 743 rows in a day (2026-09-06).
          -- The latest closed answer decides, as on the board: a posting
          -- rejected once and open since still has a page.
          AND {reads.posting_status("j", "closed")} IS DISTINCT FROM 'rejected'
        -- Freshest first by the age the boards' criteria read. A board's
        -- first pull of a Workday tenant lists its older postings with no
        -- date; ordered NULLS LAST they waited behind every dated posting,
        -- and 108,788 of the 110,462 postings waiting here were undated
        -- (3,799 of them found in the last week, 2026-11-01).
        ORDER BY COALESCE(j.date_posted::timestamp AT TIME ZONE 'UTC', j.created_at) DESC
        LIMIT %(cap)s
        """,
        {
            "retry": fetch_retry_interval(),
            "cap": cap,
            "title_screens": db.jsonb(prompt_screens.title()),
            **screening.PARAMS,
        },
    )


def _store_listed_texts(urls: list[str]) -> set[str]:
    """Store, as 'listing text', the text a board's listing carried for each
    of these postings, and return the urls stored.

    Ingest stores a listing's text only for the postings it caches, so a
    posting it left to this backfill (undated, or upserted while another
    worker's backfill ran before the pull reached its own caching) had its
    text on record and was fetched from the page anyway. On 2026-12-05 that
    was 20 Amazon postings fetched 9 minutes after their pull upserted them,
    and every undated Allianz posting, the whole of both sources' ATS text
    collapses that day. Over the 8 days to 2026-12-07, 3,911 postings were
    first read from their page although their listing carried the text.

    A text too short to clear the backlog is not stored: it would bring the
    posting back once the retry window passed, and the page is the next
    thing to try."""
    rows = db.query(
        f"SELECT url, {listings.COLUMNS} FROM listings "
        "WHERE url = ANY(%s) AND (description <> '' OR description_object IS NOT NULL)",
        (urls,),
    )
    cache: BundleCache = {}
    listed: list[page_fetches.Fetch] = []
    for row in rows:
        try:
            text = listings.resolve([row], cache=cache)[0]["description"]
        except PayloadUnavailable:
            # The page is still there to fetch; a bundle that cannot be read
            # now is not a reason to leave the posting without text.
            logger.warning(f"content backfill: listing text unreadable for {row['url']}")
            continue
        if len(text) > MIN_CONTENT_CHARS:
            listed.append(page_fetches.Fetch(row["url"], "passed", "listing text", text))
    if listed:
        page_fetches.record_many(listed)
    return {f.url for f in listed}


async def handle_fetch_missing_content(task_id: int, payload: dict[str, Any]) -> None:
    """Walks the backlog of postings nobody ever scraped and caches their
    pages, so the verification, filter and pay sweeps reach them. A posting
    whose board's listing carried its text gets that text, as ingest would
    have stored it, and its page is not fetched.
    Self-limiting: once every posting has content it finds nothing and costs
    nothing."""
    cap = max(1, payload.get("limit") or CONTENT_BACKFILL_PER_CYCLE.read())
    rows = _backlog(cap)
    if not rows:
        set_progress(task_id, 0, 0, "no content gaps")
        return
    listed = await asyncio.to_thread(_store_listed_texts, [r["url"] for r in rows])
    rows = [r for r in rows if r["url"] not in listed]
    if not rows:
        set_progress(task_id, len(listed), len(listed), f"stored {len(listed)} listing texts")
        return
    total = len(rows)
    done = fetched = 0
    scrape_sem = asyncio.Semaphore(SCRAPE_CONCURRENCY)

    async def fetch(row: dict[str, Any]) -> bool:
        content, _closure = await page_refresh.refresh_content(
            row["url"],
            company=row["company"],
            job_title=row["title"],
            context="content-backfill",
            scrape_sem=scrape_sem,
        )
        return bool(content)

    limiter = AdaptiveLimiter()
    next_row = 0
    pending: dict[asyncio.Task[bool], dict[str, Any]] = {}
    while next_row < total or pending:
        while next_row < total and len(pending) < limiter.limit:
            pending[asyncio.create_task(fetch(rows[next_row]))] = rows[next_row]
            next_row += 1
        if not pending:
            break
        finished, _ = await asyncio.wait(pending.keys(), return_when=asyncio.FIRST_COMPLETED)
        for fetching in finished:
            row = pending.pop(fetching)
            done += 1
            try:
                if fetching.result():
                    fetched += 1
                limiter.record()
            except Exception:
                limiter.record(error=True)
                logger.exception(f"content backfill failed for {row['url']}")
            if done % 10 == 0:
                set_progress(task_id, done, total, f"fetched {fetched} pages")
        if cancelled(task_id):
            for fetching in pending:
                fetching.cancel()
            return
    set_progress(
        task_id,
        total,
        total,
        f"cached {fetched} of {total} pages and {len(listed)} listing texts",
    )
