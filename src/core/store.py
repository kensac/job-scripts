"""The answer ledger's writer.

`add_ai_results` appends model answers to `ai_queries`, each pointing at the
page fetch it read and the model call that produced it. `decided_custom_urls`
reads the ledger back for a sweep: which urls already hold a decided answer
under a filter, so the check need not run again.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any, LiteralString, cast

from psycopg import Connection

from core import query_instructions, verdict_reads
from core.env import WORKER_NAME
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
        "worker": WORKER_NAME,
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
    task 5834132 asked it 23,394 times from a worker ~103 ms a trip away,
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
