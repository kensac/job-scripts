"""Shared database pool and transaction-aware connections.

Use connection() for reads and writes that must join an existing transaction.
Use transaction() around atomic domain writes, usage and receipt acknowledgement.
Keep provider calls outside database transactions. Pool capacity is configurable
through JOBTRACKER_DB_POOL_MAX; changing it requires a separate measurement.
"""

from __future__ import annotations

import atexit
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from core.connection_settings import connect_kwargs

# The process environment only, never .env. When this module loaded .env, every
# local command that imported it (make api, make migrate, a tool's --help)
# connected to production, because .env held production's DSN under this name.
# The fleet sets DATABASE_URL in its compose files; the Makefile sets it to the
# checkout's throwaway database. See docs/agents/reading-production.md.
DATABASE_URL = os.environ["DATABASE_URL"]

# Preserve the combined capacity of the original API and storage pools.
MAX_SIZE = int(os.environ.get("JOBTRACKER_DB_POOL_MAX", "20"))

# Instrumented BEFORE the pool opens its first connection: the instrumentor
# wraps connections as they are made, so a connection opened here at import
# and instrumented later in telemetry.init produced no spans for the queries
# it ran. A trace of a 7 s board read showed the count query and then
# six seconds of nothing, which was the page query on that first connection.
# Without a tracer provider yet this is a no-op that becomes live once
# telemetry.init sets one. It sits in this module, above the pool, because
# the ordering is the point: called from another module, whichever imported
# first would decide whether it held.
try:
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

    PsycopgInstrumentor().instrument()
except ImportError:  # pragma: no cover - the exporter is a runtime dependency
    pass

pool = ConnectionPool(
    DATABASE_URL,
    min_size=1,
    max_size=MAX_SIZE,
    kwargs={"row_factory": dict_row, **connect_kwargs()},
    open=True,
)
atexit.register(pool.close)


_transaction_connection: ContextVar[Connection[dict[str, Any]] | None] = ContextVar(
    "transaction_connection", default=None
)


@contextmanager
def connection() -> Iterator[Connection[dict[str, Any]]]:
    active = _transaction_connection.get()
    if active is not None:
        yield active
    else:
        with pool.connection() as conn:
            yield conn


def is_stale_plan(exc: BaseException) -> bool:
    """A prepared statement whose result columns changed under it.

    psycopg prepares a statement on a connection once it has run
    prepare_threshold (5) times. A migration that adds a column to a table
    such a statement reads with `*` then makes every later run of it fail
    with this error (SQLSTATE 0A000). On 2026-12-06 one roll added three
    columns to sources, and a worker started before the migration failed
    253 pulls in 50 seconds on `SELECT * FROM sources`, until it restarted.
    0A000 also covers features Postgres lacks, which are real defects, so the
    message is matched as well as the type."""
    return isinstance(exc, psycopg.errors.FeatureNotSupported) and (
        "cached plan must not change result type" in str(exc)
    )


def _forget_prepared(conn: Connection[dict[str, Any]]) -> None:
    """Drop every statement this connection prepared, on the server and in
    psycopg's cache: psycopg reads a DEALLOCATE ALL it runs and clears its own
    names, so the next run of each statement plans afresh.

    Only for a connection in autocommit. In a transaction the error has
    aborted it, and the rollback that follows clears the same state (psycopg
    does that on every rollback). In autocommit nothing does: psycopg keeps
    the stale name, and the same statement fails on that connection for as
    long as the connection lives, which is what held the 253 pulls."""
    conn.execute("DEALLOCATE ALL")


@contextmanager
def statement() -> Iterator[Connection[dict[str, Any]]]:
    """A connection for exactly one statement: the open transaction's when
    there is one, otherwise a pooled connection in autocommit.

    One statement is atomic either way, but an implicit transaction costs
    two extra round trips: BEGIN before it and COMMIT when the pool takes the
    connection back. On a host far from the database that is most of the
    cost. Measured from a laptop against production on 2026-10-10: 339 ms a
    statement in an implicit transaction, 112 ms in autocommit. The worker's
    housekeeping is made of such statements, and on a worker about 103 ms from
    the database it held the worker about 28 s of every minute between tasks.

    Only for one statement. A block that runs several and relies on them
    committing together uses transaction(), or connection() inside one."""
    active = _transaction_connection.get()
    if active is not None:
        yield active
        return
    with pool.connection() as conn:
        conn.autocommit = True
        try:
            yield conn
        except psycopg.errors.FeatureNotSupported as exc:
            # The caller's statement cannot be rerun from here; the
            # connection is healed so the next one on it succeeds.
            if is_stale_plan(exc) and not conn.closed:
                _forget_prepared(conn)
            raise
        finally:
            if not conn.closed:
                conn.autocommit = False


def run_statement[T](work: Callable[[Connection[dict[str, Any]]], T]) -> T:
    """`work` run on statement()'s connection, run once more on the same
    connection when it fails on a stale prepared statement (is_stale_plan).

    `work` must be one statement and reading its result, so running it again
    is the same as running it once: the failed run did nothing, because the
    error is raised before the statement executes. In the open transaction()
    it is not retried. The error has aborted the transaction, so only
    rerunning the whole unit of work from its start would be correct; the
    worker does that by requeuing the task (api.worker_lifecycle.execution)."""
    retry = _transaction_connection.get() is None
    with statement() as conn:
        try:
            return work(conn)
        except psycopg.errors.FeatureNotSupported as exc:
            if not (retry and is_stale_plan(exc)) or conn.closed:
                raise
        _forget_prepared(conn)
        return work(conn)


@contextmanager
def transaction() -> Iterator[None]:
    """Keep helper calls and nested board writes on one atomic connection."""
    with connection() as conn, conn.transaction():
        token = _transaction_connection.set(conn)
        try:
            yield
        finally:
            _transaction_connection.reset(token)


@contextmanager
def rehearsal() -> Iterator[None]:
    """A transaction() that is always rolled back: its statements see each
    other's writes, and none of them is kept. Nested in an open transaction,
    it is a savepoint, so only its own writes are undone."""
    with transaction():
        yield
        raise psycopg.Rollback()


def in_transaction() -> bool:
    return _transaction_connection.get() is not None
