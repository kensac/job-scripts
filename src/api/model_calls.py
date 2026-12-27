"""The ledger of paid model calls: one row per provider request, and the
usage shape every call reports its tokens in.

`record` is the only writer of `model_calls`, and it prices each row, so a
call's cost is decided in one place at the time it ran. `usage_counts` is
the shape a row is written from: a live call's (api.ai), a batch item's
(`batch_usage`), and a paid call whose answer failed to parse
(`PaidParseError`). Batch items are
recorded by the receipt checkpoint, which every collected result passes
through; live calls by the live writers in `api.budget`. The design, and the
production measurements that say the sources agree, are in
docs/agents/architecture-migration.md ("The ledger of paid model calls").
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from api import db
from core import pricing
from core.batch.specs import BatchResult


def usage_counts(
    prompt: int,
    completion: int,
    total: int,
    cached: int = 0,
    cache_write: int | None = None,
    reasoning: int = 0,
) -> dict[str, int | None]:
    """The token counts every call records, with zero for a count the
    provider left out. cache_write stays None when the provider does not
    report it at all.

    Cached and reasoning tokens are SUBSETS of prompt and completion
    respectively, not additions: they are reported so spend can be attributed,
    never summed into the total."""
    return {
        "prompt_tokens": prompt or 0,
        "completion_tokens": completion or 0,
        "total_tokens": total or (prompt or 0) + (completion or 0),
        "cached_tokens": cached or 0,
        "cache_write_tokens": cache_write,
        "reasoning_tokens": reasoning or 0,
    }


def batch_usage(usage: dict | None) -> dict[str, int | None]:
    """The token counts of one batch result line, from its Responses-shaped
    usage object; empty when the line reported none."""
    if not usage:
        return {}
    details = usage.get("input_tokens_details") or {}
    return usage_counts(
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        usage.get("total_tokens", 0),
        details.get("cached_tokens", 0),
        details.get("cache_write_tokens") if "cache_write_tokens" in details else None,
        (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0),
    )


class PaidParseError(ValueError):
    """An unusable provider response whose reported usage must still be recorded."""

    def __init__(self, message: str, usage: dict[str, int | None]):
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True)
class Payer:
    """Who a call is charged to. Neither id is the fleet."""

    user_id: int | None = None
    managed_board_id: int | None = None

    def __post_init__(self) -> None:
        if self.user_id is not None and self.managed_board_id is not None:
            raise ValueError("a call has one payer")

    @property
    def kind(self) -> str:
        if self.user_id is not None:
            return "user"
        return "fleet" if self.managed_board_id is None else "managed_board"

    @property
    def id(self) -> int | None:
        return self.user_id if self.user_id is not None else self.managed_board_id


FLEET = Payer()

_INSERT = (
    "INSERT INTO model_calls (created_at, purpose, model, payer, user_id, managed_board_id, "
    "key_source, batched, task_id, provider_batch_id, custom_id, prompt_tokens, "
    "completion_tokens, total_tokens, cached_tokens, cache_write_tokens, reasoning_tokens, "
    "cost_usd, duration_ms, source) VALUES "
    "(COALESCE(%(created_at)s, now()), %(purpose)s, %(model)s, %(payer)s, %(user_id)s, "
    "%(managed_board_id)s, %(key_source)s, %(batched)s, %(task_id)s, %(provider_batch_id)s, "
    "%(custom_id)s, %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s, "
    "%(cached_tokens)s, %(cache_write_tokens)s, %(reasoning_tokens)s, %(cost_usd)s, "
    "%(duration_ms)s, %(source)s) "
    "ON CONFLICT (provider_batch_id, custom_id) DO NOTHING"
)


@dataclass(frozen=True)
class Call:
    purpose: str
    model: str | None
    payer: Payer
    key_source: str
    # The normalised shape `usage_counts` builds.
    usage: Mapping[str, int | None]
    task_id: int | None = None
    provider_batch_id: str | None = None
    custom_id: str | None = None
    # Set only by the backfill: when the call was made, and what it was
    # copied from. A call recorded as it happens takes now() and 'call'.
    created_at: datetime.datetime | None = None
    source: str = "call"
    # Wall time of a live call; a batch item has none of its own.
    duration_ms: int | None = None


def _row(call: Call) -> dict[str, Any] | None:
    """The row a call is written as, or None when its provider reported no
    tokens: that call was not billed and is not a row."""
    usage = call.usage
    if not usage.get("total_tokens"):
        return None
    prompt = usage.get("prompt_tokens") or 0
    completion = usage.get("completion_tokens") or 0
    cached = usage.get("cached_tokens") or 0
    cache_write = usage.get("cache_write_tokens")
    return {
        "created_at": call.created_at,
        "source": call.source,
        "purpose": call.purpose,
        "model": call.model,
        "payer": call.payer.kind,
        "batched": call.provider_batch_id is not None,
        "user_id": call.payer.user_id,
        "managed_board_id": call.payer.managed_board_id,
        "key_source": call.key_source,
        "task_id": call.task_id,
        "provider_batch_id": call.provider_batch_id,
        "custom_id": call.custom_id,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": usage.get("total_tokens"),
        "cached_tokens": cached,
        "cache_write_tokens": cache_write,
        "reasoning_tokens": usage.get("reasoning_tokens") or 0,
        "cost_usd": pricing.estimate_cost_usd(
            call.model,
            prompt,
            completion,
            cached_tokens=cached,
            cache_write_tokens=cache_write,
            batched=call.provider_batch_id is not None,
        ),
        "duration_ms": call.duration_ms,
    }


def record(calls: Iterable[Call]) -> None:
    """Write each call once; a batch item already recorded is left alone."""
    rows = [row for row in map(_row, calls) if row is not None]
    if rows:
        db.executemany(_INSERT, rows)


def record_live(call: Call) -> int | None:
    """Write one live call and return its id, which the answer it produced
    points at (ai_queries.model_call_id). None when it was not billed."""
    if call.provider_batch_id is not None:
        raise ValueError("a batch item is recorded by the receipt checkpoint")
    row = _row(call)
    if row is None:
        return None
    written = db.query_one(_INSERT + " RETURNING id", row)
    assert written is not None
    return written["id"]


def record_batch_items(results: Iterable[BatchResult]) -> None:
    """One row per collected batch item, from its receipt and its batch.

    Purpose, model and payer come from the batch's `ai_batches` row. A batch
    whose payer was never recorded (submitted before payers were) writes
    nothing here: its calls are the backfill's, not a guess at who paid.
    """
    paid = [result for result in results if result.batch_id and result.usage]
    if not paid:
        return
    batches = {
        row["provider_batch_id"]: row
        for row in db.query(
            "SELECT provider_batch_id, task_id, purpose, model, payer, payer_id FROM ai_batches "
            "WHERE provider_batch_id = ANY(%s) AND payer IS NOT NULL",
            (list({result.batch_id for result in paid}),),
        )
    }
    calls = []
    for result in paid:
        batch = batches.get(result.batch_id)
        if batch is None:
            continue
        payer = Payer(
            user_id=batch["payer_id"] if batch["payer"] == "user" else None,
            managed_board_id=batch["payer_id"] if batch["payer"] == "managed_board" else None,
        )
        calls.append(
            Call(
                purpose=batch["purpose"],
                model=batch["model"],
                payer=payer,
                # Batches run on the server's key. A person's or a board's
                # share of it is 'owner', as the old usage ledger booked it.
                key_source="server" if payer == FLEET else "owner",
                usage=batch_usage(result.usage),
                task_id=batch["task_id"],
                provider_batch_id=result.batch_id,
                custom_id=result.custom_id,
            )
        )
    record(calls)


# --- Readers ------------------------------------------------------------------
#
# A row is one request except a backfilled batch that kept no per-request
# record, which stands for `requests` of them, so a count of calls is
# SUM(requests), never COUNT(*). key_source is NULL on calls whose record did
# not say whose key (live filter answers before 2026-09-13).


def user_spend_by_day(user_id: int) -> list[dict[str, Any]]:
    """A person's last 30 days, by day (the session's timezone) and key."""
    return db.query(
        """
        SELECT created_at::date AS day, key_source,
               SUM(total_tokens) AS tokens, SUM(requests) AS calls,
               COALESCE(SUM(cost_usd), 0) AS cost_usd,
               COALESCE(SUM(requests) FILTER (WHERE cost_usd IS NULL), 0) AS unpriced_calls
        FROM model_calls WHERE user_id = %s AND created_at > now() - interval '30 days'
        GROUP BY 1, 2 ORDER BY 1
        """,
        (user_id,),
    )


def user_spend_by_purpose(user_id: int) -> list[dict[str, Any]]:
    """A person's calls over all time, by purpose and model."""
    return db.query(
        """
        SELECT purpose, model, SUM(total_tokens) AS tokens, SUM(requests) AS calls,
               COALESCE(SUM(cost_usd), 0) AS cost_usd,
               COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
               SUM(cache_write_tokens) AS cache_write_tokens,
               COALESCE(SUM(requests) FILTER (WHERE cache_write_tokens IS NULL), 0)
                   AS cache_write_unknown_calls,
               COALESCE(SUM(requests) FILTER (WHERE cost_usd IS NULL), 0) AS unpriced_calls
        FROM model_calls WHERE user_id = %s GROUP BY 1, 2 ORDER BY 3 DESC
        """,
        (user_id,),
    )


# A batch's totals, summed from its calls for a query that has `b` on
# ai_batches. A batch with no calls yet reads zero tokens and no cost, as the
# columns that used to hold these did before collection. Cache writes and
# cost are NULL when any call's are, which is what they are not known for.
BATCH_TOTALS = """
    LEFT JOIN LATERAL (
        SELECT COALESCE(sum(prompt_tokens), 0)::bigint AS input_tokens,
               COALESCE(sum(completion_tokens), 0)::bigint AS output_tokens,
               CASE WHEN bool_and(cache_write_tokens IS NOT NULL)
                    THEN sum(cache_write_tokens) END AS cache_write_tokens,
               CASE WHEN bool_and(cost_usd IS NOT NULL) THEN sum(cost_usd) END AS est_cost_usd
        FROM model_calls m WHERE m.provider_batch_id = b.provider_batch_id
    ) totals ON true
"""


_USAGE_COLUMNS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cached_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "cost_usd",
)

# An answer's share of its call, as select-list columns for a query that has
# the answer as `q`, its call as `m` and the call's first answer as
# `c.first_id`: the call's numbers on the first answer naming it, zeros on
# its siblings, none on an answer naming no call. A sibling's cost is NULL
# where the call's is, so an unpriced call is unpriced on every answer.
USAGE_SHARES = ",\n".join(
    f"CASE WHEN q.model_call_id IS NULL THEN NULL WHEN q.id = c.first_id THEN m.{c} "
    f"ELSE {'m.cost_usd * 0' if c == 'cost_usd' else '0'} END AS {c}"
    for c in _USAGE_COLUMNS
)


def answers_with_usage(scope: str) -> str:
    """The answers `scope` selects (a predicate over ai_queries `q`), each with
    its call's usage, as a subquery to alias: the first answer naming a call
    carries the call's numbers and its siblings zeros, how the writers stored
    them, and an answer naming no call none.

    For readers that aggregate a window. ledger_rows gives each row the same
    values through lookups in its select list, which suits a page of rows and
    not a sum over a month: measured on production on 2026-10-10, the 30-day
    spend cuts took 6.6 s on ai_queries and 11 min 51 s through those
    lookups. Here the call is one join and the first answer per call one
    aggregate, which idx_ai_queries_model_call serves as an index-only scan.
    The aggregate spans every answer, not only the scope: a custom answer
    whose closed sibling falls outside the scope is still a sibling.
    """
    return f"""(
        SELECT q.id, q.created_at, q.config_name, q.url, q.check_type, q.status, q.model,
               q.prompt_hash, q.filter_name, q.batch_id,
               {USAGE_SHARES}
        FROM ai_queries q
        LEFT JOIN model_calls m ON m.id = q.model_call_id
        LEFT JOIN (
            SELECT model_call_id, min(id) AS first_id FROM ai_queries
            WHERE model_call_id IS NOT NULL GROUP BY model_call_id
        ) c ON c.model_call_id = q.model_call_id
        WHERE {scope}
    )"""
