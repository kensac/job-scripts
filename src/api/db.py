"""Raw SQL for the API and the worker.

The helpers run hand-written SQL and return rows as dicts (or as a named row
type, with query_as); they never build a query. Each runs in the open
transaction() when there is one and otherwise as one autocommit statement
(core.pool.run_statement). A setting is read through the registry
(api.config_types.ConfigKey.read), not here.
"""

from __future__ import annotations

import datetime
import decimal
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, LiteralString, cast

from psycopg.types.json import Jsonb

# The pool and its instrumentation live in core.pool, shared by store and
# catalog writes. Callers take a transaction, or a connection of their own,
# through this module as db.transaction() and db.pool.
from core.pool import connection as _connection
from core.pool import pool as pool
from core.pool import rehearsal as rehearsal
from core.pool import run_statement
from core.pool import transaction as transaction


def _as_query(sql: str) -> LiteralString:
    """Centralize the LiteralString cast for queries built from whitelisted SQL fragments.

    Runtime SQL only interpolates whitelisted fragments; a user value always travels
    as a bound parameter.
    """
    return cast("LiteralString", sql)


def query(sql: str, params: Any = None) -> list[dict[str, Any]]:
    """Every row the statement returns."""
    return run_statement(
        lambda conn: [dict(r) for r in conn.execute(_as_query(sql), params).fetchall()]
    )


def query_one(sql: str, params: Any = None) -> dict[str, Any] | None:
    """The statement's first row, or None."""
    row = run_statement(lambda conn: conn.execute(_as_query(sql), params).fetchone())
    return dict(row) if row else None


def query_as[Row](row: type[Row], sql: str, params: Any = None) -> list[Row]:
    """Run raw SQL and construct `row(**r)` per result row (raises TypeError on column drift).

    Not an ORM and must not become one: hot-path SQL carries query plans measured
    against production, and a query builder would hide them.
    """
    return run_statement(
        lambda conn: [row(**r) for r in conn.execute(_as_query(sql), params).fetchall()]
    )


def query_one_as[Row](row: type[Row], sql: str, params: Any = None) -> Row | None:
    """query_as for the first row, or None."""
    got = run_statement(lambda conn: conn.execute(_as_query(sql), params).fetchone())
    return row(**got) if got else None


def execute(sql: str, params: Any = None) -> None:
    """Run a statement whose result is not read."""
    run_statement(lambda conn: conn.execute(_as_query(sql), params))


@contextmanager
def pipeline() -> Iterator[None]:
    """Batch write-only statements in a psycopg pipeline; replies are read on exit."""
    with _connection() as conn, conn.pipeline():
        yield


def execute_count(sql: str, params: Any = None) -> int:
    """Execute a statement and return its affected rowcount."""
    return run_statement(lambda conn: conn.execute(_as_query(sql), params).rowcount)


def _json_default(value: Any) -> Any:
    """Coerce SQL result types (Decimal, date/datetime) that json.dumps rejects."""
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return str(value)


def jsonb(value: Any) -> Jsonb:
    """A value to bind as jsonb, with the SQL types json.dumps rejects
    coerced (_json_default)."""
    return Jsonb(value, dumps=lambda v: json.dumps(v, default=_json_default))


def contains_pattern(text: str) -> str:
    """A LIKE/ILIKE pattern matching any value that contains `text` literally.

    `%`, `_` and the backslash are escaped, so a search for `100%` or
    `c_level` matches those characters and nothing else. Postgres's default
    LIKE escape character is the backslash, so the SQL needs no ESCAPE clause.
    """
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def executemany(sql: str, params: Any) -> None:
    """Run one statement for each parameter set, on one connection."""
    with _connection() as conn:
        conn.cursor().executemany(_as_query(sql), params)
