"""Schema changes to busy tables, made without queueing behind a long
transaction.

Every api and worker runs `alembic upgrade head` at start (api.schema.init_schema).
A statement that needs a table lock (CREATE TRIGGER, ALTER TABLE, a plain
CREATE INDEX) waits for every transaction holding a conflicting lock, and
while it waits every later writer of the table queues behind it. On
2026-12-09 a CREATE TRIGGER on listings waited on an upsert whose worker had
vanished mid-transaction, failed on its lock_timeout, and every container of
the roll refused to start: the site was down for 21 minutes.

`run_locked` makes such a change in its own short transaction with a short
lock_timeout, so it holds writers back for at most one attempt, and retries
with backoff for a bounded time, logging who holds the table each time. Past
the budget it raises LockUnavailable naming them, and the start fails with
that reason instead of a bare lock timeout. Statements are retried whole, so
each must be idempotent (IF NOT EXISTS, CREATE OR REPLACE, a DROP ... IF
EXISTS before a CREATE), and a migration splits its work by table, so one busy
table does not hold up the others:

    with op.get_context().autocommit_block():
        conn = op.get_bind().connection.driver_connection
        run_locked(conn, ["ALTER TABLE listings ADD COLUMN IF NOT EXISTS ..."], tables=["listings"])

A migration that takes a lock on a table in HOT_TABLES goes through here;
tests/test_migration_locks.py holds new migrations to it.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from typing import Any, LiteralString

import psycopg
from psycopg import sql

logger = logging.getLogger(__name__)

# The tables writers hold for the length of a pull, a chunk or a heartbeat
# burst, so a lock on one queues work fleet-wide.
HOT_TABLES = (
    "listings",
    "jobs",
    "tasks",
    "page_fetches",
    "ai_queries",
    "batch_requests",
    "batch_result_receipts",
)

# How long one attempt waits for its locks, which is how long it can hold
# the writers queued behind it. A listings upsert of a large board commits in
# well under this (mean 0.8 ms a row, pg_stat_statements, 2026-12-09).
ATTEMPT_LOCK_TIMEOUT_MS = 2000

# How long a start keeps trying before it gives up. Above the two minutes
# in which a server notices a vanished client (core.connection_settings),
# so an orphaned transaction ends inside it; below the ten-minute window in
# which a roll's health checks expect the api to answer.
BUDGET_SECONDS = 540.0

# Backoff between attempts: doubling from one second, at most thirty.
_FIRST_WAIT = 1.0
_LONGEST_WAIT = 30.0


class LockUnavailable(RuntimeError):
    """The tables stayed locked by other transactions for the whole budget."""


def holders(conn: psycopg.Connection[Any], tables: Sequence[str]) -> list[str]:
    """Who holds a granted lock on any of `tables`, oldest transaction first,
    as a line each for the log."""
    rows = conn.execute(
        "SELECT DISTINCT a.pid, a.xact_start, a.state, a.wait_event, "
        "round(extract(epoch FROM now() - a.xact_start)) AS age, "
        "left(regexp_replace(a.query, '\\s+', ' ', 'g'), 100) AS query "
        "FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
        "WHERE l.granted AND l.relation = ANY(%s::regclass[]) AND a.pid <> pg_backend_pid() "
        "ORDER BY a.xact_start NULLS LAST LIMIT 5",
        (list(tables),),
    ).fetchall()
    return [
        f"pid {r[0]} ({r[2]}, {r[3] or 'running'}, transaction open {r[4]} s): {r[5]}" for r in rows
    ]


def run_locked(
    conn: psycopg.Connection[Any],
    statements: Sequence[LiteralString],
    *,
    tables: Sequence[str],
    budget_seconds: float = BUDGET_SECONDS,
    attempt_timeout_ms: int = ATTEMPT_LOCK_TIMEOUT_MS,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run `statements` in one transaction under a short lock_timeout,
    retrying on a lock timeout until `budget_seconds` have passed. `conn`
    must be in autocommit (inside alembic's autocommit_block), so each
    attempt is its own transaction. Returns the attempts it took."""
    if not conn.autocommit:
        raise RuntimeError("run_locked needs a connection in autocommit (autocommit_block)")
    deadline = time.monotonic() + budget_seconds
    wait = _FIRST_WAIT
    attempt = 0
    while True:
        attempt += 1
        try:
            with conn.transaction():
                conn.execute(
                    sql.SQL("SET LOCAL lock_timeout = {}").format(sql.Literal(attempt_timeout_ms))
                )
                for statement in statements:
                    conn.execute(statement)
            if attempt > 1:
                logger.info("Locked %s on attempt %d", ", ".join(tables), attempt)
            return attempt
        except psycopg.errors.LockNotAvailable:
            held = holders(conn, tables)
            left = deadline - time.monotonic()
            if left <= 0:
                raise LockUnavailable(
                    f"Could not lock {', '.join(tables)} in {budget_seconds:.0f} s "
                    f"({attempt} attempts of {attempt_timeout_ms} ms). Held by: "
                    + ("; ".join(held) or "nothing now")
                ) from None
            pause = min(wait, left)
            logger.warning(
                "Waiting for a lock on %s: attempt %d timed out after %d ms, "
                "retrying in %.0f s (%.0f s of the budget left). Held by: %s",
                ", ".join(tables),
                attempt,
                attempt_timeout_ms,
                pause,
                left,
                "; ".join(held) or "nothing now",
            )
            sleep(pause)
            wait = min(wait * 2, _LONGEST_WAIT)
