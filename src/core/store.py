"""The answer ledger's writer, and the SQL that says what a sweep may spend on.

`add_ai_results` appends model answers to `ai_queries`, each pointing at the
page fetch it read and the model call that produced it. Beside it are the
shared SQL fragments every token-spending sweep composes, so they all agree:
which stored page text feeds a check (CONTENT_LATERAL), which boards are
fetched (SUBSCRIBED_SOURCE) and which postings may cost tokens
(AI_ELIGIBLE_JOB).
"""

from __future__ import annotations

import logging
import os
import socket
from collections.abc import Callable
from typing import Any, LiteralString, NamedTuple, cast

from psycopg import Connection

from core import query_instructions, verdict_reads
from core.pool import connection

logger = logging.getLogger(__name__)


def _as_query(sql: str) -> LiteralString:
    """Same invariant as api.db._as_query: the interpolated fragments here are
    a whitelisted column list (_INSERT_COLUMNS) or a fixed condition, never a
    caller-supplied value. Stated once so the claim is auditable in one place
    instead of per call site.
    """
    return cast("LiteralString", sql)


_INSERT_COLUMNS = [
    "config_name",
    "url",
    "check_type",
    "status",
    "reason",
    "model",
    "reasoning_effort",
    "filter_name",
    "prompt_hash",
    "company",
    "job_title",
    "instructions_id",
    "parsed_json",
    "error",
    "worker",
    "batch_id",
    "request_sha256",
    "page_fetch_id",
    "model_call_id",
]

WORKER = os.environ.get("JOBTRACKER_WORKER_NAME") or socket.gethostname()

# A batch item's call is in model_calls before any consumer writes an answer
# from it (api.ai.batch_results.checkpoint records it with the receipt), keyed
# by the batch and the item's custom_id, which is the answer's url. So every
# batched answer finds its call here, whichever consumer writes it. A live
# answer's call is recorded by its writer and passed in.
_VALUES = {
    "model_call_id": "COALESCE(%(model_call_id)s::bigint, (SELECT m.id FROM model_calls m "
    "WHERE m.provider_batch_id = %(batch_id)s AND m.custom_id = %(url)s))",
}
_INSERT_AI_RESULT = _as_query(
    f"INSERT INTO ai_queries ({', '.join(_INSERT_COLUMNS)}) "
    f"VALUES ({', '.join(_VALUES.get(c, f'%({c})s') for c in _INSERT_COLUMNS)}) RETURNING id"
)


def add_ai_results(rows: list[dict[str, Any]]) -> list[int]:
    """Insert rows built by ai_result_row in one round trip, ids in row order.

    executemany pipelines the same statement add_ai_result runs, so each row
    gets the id and values it would have had inserted alone, in this order.
    """
    if not rows:
        return []
    with connection() as conn, conn.cursor() as cursor:
        if len(rows) == 1:
            inserted = cursor.execute(_INSERT_AI_RESULT, _interned(conn, rows)[0]).fetchone()
            assert inserted is not None
            return [inserted["id"]]
        cursor.executemany(_INSERT_AI_RESULT, _interned(conn, rows), returning=True)
        ids = []
        for _ in cursor.results():
            inserted = cursor.fetchone()
            assert inserted is not None
            ids.append(inserted["id"])
        return ids


def _interned(conn: Connection[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Each distinct text once, in first-use order, which is the order the
    # per-row insert interned them in.
    ids: dict[str, int] = {}
    interned = []
    for row in rows:
        text = row["instructions"]
        if text is not None and text not in ids:
            ids[text] = query_instructions.intern(conn, text)
        interned.append({**row, "instructions_id": ids[text] if text is not None else None})
    return interned


def ai_result_row(
    url: str,
    status: str,
    reason: str | None = "",
    check_type: str = "",
    model: str | None = None,
    reasoning_effort: str | None = None,
    filter_name: str | None = None,
    prompt_hash: str | None = None,
    company: str | None = None,
    job_title: str | None = None,
    instructions: str | None = None,
    parsed_json: str | None = None,
    error: str | None = None,
    config_name: str | None = None,
    batch_id: str | None = None,
    request_sha256: str | None = None,
    page_fetch_id: int | None = None,
    model_call_id: int | None = None,
) -> dict[str, Any]:
    """One ai_queries row for add_ai_results.

    created_at is left to the database clock: comparing an app-host time with
    a batch's database time can discard a valid reverify as stale. What the
    answer was asked and what its call cost are not stored here: page_fetch_id
    names the fetch it read (core.answer_inputs rebuilds the input) and
    model_call_id the call, which model_calls priced once when it was made.
    ledger_rows reads both.
    """
    if check_type == "content":
        # No view reads a fetch stored here; it would be lost.
        raise ValueError("a page fetch is written by core.page_fetches.record")
    return {
        "config_name": config_name or os.environ.get("CONFIG_NAME"),
        "url": url,
        "check_type": check_type,
        "status": status,
        "reason": reason,
        "model": model,
        "reasoning_effort": reasoning_effort,
        "filter_name": filter_name,
        "prompt_hash": prompt_hash,
        "company": company,
        "job_title": job_title,
        "instructions": instructions,
        "parsed_json": parsed_json,
        "error": error,
        "worker": WORKER,
        "batch_id": batch_id,
        "request_sha256": request_sha256,
        "page_fetch_id": page_fetch_id,
        "model_call_id": model_call_id,
    }


def _inserting[**P](build: Callable[P, dict[str, Any]]) -> Callable[P, int]:
    def insert(*args: P.args, **kwargs: P.kwargs) -> int:
        return add_ai_results([build(*args, **kwargs)])[0]

    return insert


add_ai_result = _inserting(ai_result_row)


def decided_custom_urls(
    urls: list[str], prompt_hash: str, model: str | list[str] | None = None
) -> set[str]:
    """The urls that already have a decided custom result under a specific
    filter (by hash), so the check need not run again.

    With `model`, only verdicts produced by that model count, or by any of a
    list of models (api.verdict_equivalence); without it, any model's verdict
    is reused.

    One statement for the whole candidate list, never one per candidate. The
    per-candidate form cost three round trips each (BEGIN, the read, COMMIT):
    task 5834132 asked it 23,394 times from the `oci` worker at ~103 ms a trip,
    about two hours, against a minute or two beside the database
    (pg_stat_activity, 2026-10-04).

    Reads each url's latest such row's instruction reference and nothing else:
    reading the whole row detoasted the cached page text for an answer nobody
    used (1.32M reads in 36 hours, pg_stat_statements, 2026-10-03). A latest
    row that keeps its instructions by reference is still hydrated, so a
    missing or corrupt dictionary entry raises here and nothing is decided.
    """
    if not urls:
        return set()
    models = [model] if isinstance(model, str) else model
    clause = " AND model = ANY(%s)" if models is not None else ""
    params = (urls, prompt_hash, models) if models is not None else (urls, prompt_hash)
    with connection() as conn:
        sql = verdict_reads.latest_per(
            "url",
            "url, instructions_id",
            f"url = ANY(%s) AND check_type = 'custom' AND prompt_hash = %s{clause}",
        )
        rows = conn.execute(_as_query(sql), params).fetchall()
    query_instructions.hydrate(rows)
    return {row["url"] for row in rows}


# A page shorter than this is a login wall, an error stub or a cookie banner,
# not a posting. It is the threshold every content-consuming sweep already
# used inline; naming it here keeps the three of them from drifting apart.
# idx_page_fetches_url_text's predicate repeats the number: change both.
MIN_CONTENT_CHARS = 200


# The one spelling of "which stored page text feeds the AI for this url".
#
# The newest page text longer than MIN_CONTENT_CHARS, from page_texts.
# Formatted with the url expression to join against, so a sweep over jobs
# passes 'j.url'; every caller gets the same row for the same url.
#
# `columns` is what to take from that row. Usually input_content, but a sweep
# deciding WHETHER to re-read a page wants only the row's id: input_content is
# TOASTed and id is not, so asking "has the page changed" costs an index read
# instead of detoasting the whole corpus. Both spellings pick the same row,
# which is the point of having one lateral rather than two.
#
# Not always the same row as get_content(), which takes the newest text of
# any length.
#
# A caller taking input_content also takes content_ref and passes its rows
# through core.page_fetches.resolve: a row held by reference reads NULL here.
CONTENT_LATERAL = (
    """
        JOIN LATERAL (
            SELECT {columns} FROM page_texts q
            WHERE q.url = {url} AND q.chars > """
    + str(MIN_CONTENT_CHARS)
    + """
            ORDER BY q.id DESC LIMIT 1
        ) q ON TRUE
"""
)


# Boards a person has asked for and an admin has not switched off. Formatted
# with the source expression to test.
#
# `sources` is the catalogue of scraped boards, so joining it is what makes
# `sources.active = false` mean "stop", rather than only stopping the scrape
# while the checks kept spending - which is how `airtable1` stayed switched off
# and still cost money.
#
# This is the SCRAPER's question: which boards do we fetch pages for. It is
# narrower than AI_ELIGIBLE_JOB below and deliberately so; see there.
#
# A person's sources are their picks plus the active members of the bundles
# they follow (api.source_selection). Both predicates read the two as IN lists
# joined by OR rather than the user_source_set union: the planner guesses 200
# distinct sources for a union and walks the jobs index once per source,
# about three times slower on production (2026-10-10, measured in
# alembic 98ace4b3fc55).
SUBSCRIBED_SOURCE = """
    ({source} IN (
        SELECT us.source FROM user_sources us
        JOIN sources s ON s.name = us.source AND s.active
    ) OR {source} IN (SELECT f.source FROM user_followed_sources f))
"""

# One person's sources, for a predicate over postings.
PERSON_SOURCE = """
    ({source} IN (SELECT us.source FROM user_sources us WHERE us.user_id = {user})
     OR {source} IN (SELECT f.source FROM user_followed_sources f WHERE f.user_id = {user}))
"""


# A posting stays in verification scope when a filter picked it or a person
# acted on it. This is scope, not visibility; api.board.visibility owns what a
# person can see. Tracked jobs remain in scope after unsubscribing.
ON_A_BOARD = (
    "(EXISTS (SELECT 1 FROM user_job_working_set ws WHERE ws.job_id = {job}.id)"
    " OR EXISTS (SELECT 1 FROM user_jobs uj WHERE uj.job_id = {job}.id))"
)

# Which postings may cost tokens: the ones a person can actually reach.
# Formatted with the alias of the `jobs` row to test.
#
# One spelling, built on SUBSCRIBED_SOURCE rather than restating it. The gate
# lived only in the content backfill while every sweep that spends tokens
# selected without it. A job was scraped only if someone wanted its source and
# then checked forever regardless: over the seven days to 2026-09-03, 5,801
# calls and 6.7M tokens went to postings no user could open, against 14,345
# calls and 24.7M tokens that reached someone (#303).
#
# Reachable is WIDER than subscribed, and the two must not be collapsed.
# Gating on subscription alone would have stopped re-checking 5,342 active
# `sheet_import` postings - a person's own imported application history, which
# board.py serves to every user and which no board supplies. (Since
# 2026-10-10 sheet_import is a switched-off source, so the sweeps' availability
# gate, catalog.IS_AVAILABLE, keeps them out before reachability is asked.)
# So two more clauses:
#
#   - It did not come from a board at all. A source absent from the catalogue
#     is one a PERSON put there: an upload, a sheet import. There is no
#     subscription to look for. This is also why SUBSCRIBED_SOURCE can
#     inner-join without going quiet on a subscription whose catalogue row went
#     missing - user_sources.source has no foreign key, and this clause catches
#     that case.
#   - It is already on somebody's board (ON_A_BOARD). A posting a person kept
#     stays answerable after they unsubscribe from where it came from.
#
# Those two clauses are why the content backfill keeps SUBSCRIBED_SOURCE and
# does not use this. Scraping and spending are different questions: a posting
# on a board already gets its page on demand when it is re-verified, and
# widening the backfill to reach them turned a 525ms query into a 7.5s one to
# queue 4,822 pages nobody had asked to re-fetch.
#
# Evaluated on every sweep rather than stamped onto rows, so subscribing to a
# source makes its jobs eligible on the next cycle and needs no backfill.
AI_ELIGIBLE_JOB = (
    """
    (
        """
    + SUBSCRIBED_SOURCE.format(source="{job}.source").strip()
    + """
        OR NOT EXISTS (SELECT 1 FROM sources s WHERE s.name = {job}.source)
        OR """
    + ON_A_BOARD
    + """
    )
"""
)


class Page(NamedTuple):
    """Page text and the fetch it came from, which an answer judging the text
    points at (ai_queries.page_fetch_id). `own` is False for a fetch just
    made whose text is not the posting's (page_text_rejections): only the
    closed check reads such a page, since a closure page is evidence; no
    question about the posting's content is asked of it. Text read through
    page_texts is always the posting's own."""

    fetch_id: int
    text: str
    own: bool = True


def get_contents(urls: list[str]) -> dict[str, Page]:
    """Newest page text per URL, with the same eligibility as get_content."""
    if not urls:
        return {}
    with connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT ON (url) url, id, input_content, content_ref FROM page_texts "
            "WHERE url = ANY(%s) ORDER BY url, id DESC",
            (urls,),
        ).fetchall()
    from core.page_fetches import resolve

    return {row["url"]: Page(row["id"], row["input_content"]) for row in resolve(rows)}


def get_content(url: str) -> str | None:
    """Most recent page text fetched for a url (page_texts)."""
    with connection() as conn:
        row = conn.execute(
            "SELECT input_content, content_ref FROM page_texts "
            "WHERE url = %s ORDER BY id DESC LIMIT 1",
            (url,),
        ).fetchone()
    from core.page_fetches import resolve

    return resolve([row])[0]["input_content"] if row else None


def submitted_custom_ids(provider_batch_id: str) -> list[str]:
    """The ids of the requests frozen for the task that submitted this batch.

    A superset of the batch's own requests when the task submitted several
    waves, which is all a caller mapping results back by id needs."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT q.custom_id FROM ai_batches b JOIN batch_requests q ON q.task_id = b.task_id "
            "WHERE b.provider_batch_id = %s",
            (provider_batch_id,),
        )
        return [row["custom_id"] for row in cur.fetchall()]


def record_batch_errors(provider_batch_id: str, errors: dict[str, str]) -> None:
    """Every per-request error a batch returned, as the provider wrote it.

    The batch row counts failures; only the text says whether the submission
    was rejected (every request, one reason) or a few inputs were bad. It was
    read at collection and dropped by every handler that skips errored
    results, so 21,525 failed requirements requests on 2026-09-04 left no
    reason anywhere. Stored whole.
    """
    rows = [(provider_batch_id, cid, err) for cid, err in errors.items() if err]
    if not rows:
        return
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO ai_batch_errors (provider_batch_id, custom_id, error) VALUES (%s, %s, %s)",
            rows,
        )
