"""Spend a submitted batch holds until it is collected.

A provider bills a batch from the moment it accepts it, but its calls reach
the ledger (`model_calls`) only when its results are collected, up to a day
later (two on Gemini). Counted from the ledger alone, every submission in
between passed the cap's pre-check against spend that left out the batches
still running, so one cycle's submissions, or several cycles' while earlier
batches ran, could together pass the cap many times over.

So a batch reserves its projected cost, and its payer's projected tokens, on
its `ai_batches` row when the provider accepts it. Every cap and budget check
counts the ledger plus the reservations still open. Collection settles a
reservation in the transaction that writes the batch's calls to the ledger,
so the batch is never counted twice nor left out. A reservation nothing will
settle is released: its task is no longer live (failed or cancelled), or it
has passed its vendor's completion window and a collection grace, after which
the provider has ended the batch whatever was recorded.
"""

from __future__ import annotations

from decimal import Decimal

from api import db

# Collection follows a batch's end within a poll (a minute) and a claim, so an
# hour past the vendor's window is ample, and it bounds how long a batch the
# provider lost holds spending off.
COLLECTION_GRACE_SECONDS = 3600

# A reservation that still counts. The one rendering every reader uses.
OPEN = "settled_at IS NULL AND reserved_until > now()"

# Tasks that will still collect their batches, as the batch poller counts them.
_LIVE_TASK = "('awaiting_batch', 'pending', 'running', 'waiting')"


def reserve(batch_id: str, usd: Decimal, tokens: int, window_seconds: int) -> None:
    """Hold a newly accepted batch's projected cost and tokens. Written once:
    a repeated submission event leaves the first reservation as it was."""
    db.execute(
        "UPDATE ai_batches SET reserved_usd = %(usd)s, reserved_tokens = %(tokens)s, "
        "reserved_until = submitted_at + make_interval(secs => %(secs)s) "
        "WHERE provider_batch_id = %(bid)s AND reserved_until IS NULL",
        {
            "usd": usd,
            "tokens": tokens,
            "secs": window_seconds + COLLECTION_GRACE_SECONDS,
            "bid": batch_id,
        },
    )


def settle(batch_ids: list[str]) -> None:
    """Replace these batches' reservations with their ledger rows. Called in
    the transaction that writes those rows, so a check never sees both."""
    if batch_ids:
        db.execute(
            "UPDATE ai_batches SET settled_at = now() "
            "WHERE provider_batch_id = ANY(%s) AND settled_at IS NULL",
            (batch_ids,),
        )


def release_unsettleable() -> int:
    """Release reservations nothing will settle: the batch's task is no longer
    live, so nothing will collect it, or the reservation has lapsed. A lapsed
    one already stopped counting; releasing it records when. Returns how many."""
    rows = db.query(
        f"""
        UPDATE ai_batches SET settled_at = now()
        WHERE settled_at IS NULL AND reserved_until IS NOT NULL
          AND (reserved_until <= now()
               OR NOT EXISTS (SELECT 1 FROM tasks t WHERE t.id = ai_batches.task_id
                              AND t.status IN {_LIVE_TASK}))
        RETURNING id
        """
    )
    return len(rows)


# Dollars the open reservations hold, as a scalar subquery. Every batch runs
# on the instance's keys, so all of them count against the weekly cap.
INSTANCE_RESERVED_SQL = f"(SELECT COALESCE(SUM(reserved_usd), 0) FROM ai_batches WHERE {OPEN})"


def person_reserved_sql(user_id_param: str) -> str:
    """Tokens a person's open reservations hold, as a scalar subquery over the
    parameter named `user_id_param`."""
    return (
        "(SELECT COALESCE(SUM(reserved_tokens), 0) FROM ai_batches "
        f"WHERE payer = 'user' AND payer_id = %({user_id_param})s AND {OPEN})"
    )
