"""Raw SQL for the API and the worker, the schema at startup, and app_config.

The helpers run hand-written SQL and return rows as dicts (or as a named row
type, with query_as); they never build a query. Each runs in the open
transaction() when there is one and otherwise as one autocommit statement
(core.pool.run_statement). init_schema migrates to head and seeds defaults, and
get_config reads a setting with its registered default as the fallback.
"""

from __future__ import annotations

import datetime
import decimal
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, LiteralString, cast

from psycopg.types.json import Jsonb

from api import database_requirements
from api.admin_groups import ADMIN_GROUPS, INTERNAL_GROUPS
from api.config import CONFIG_KEYS

# The pool and its instrumentation live in core.pool, shared by store and
# catalog writes.
from core.pool import DATABASE_URL, pool, run_statement, transaction
from core.pool import connection as _connection

# Weekly owner-key token budgets by group. Seeded once with ON CONFLICT DO
# NOTHING so runtime edits via /v1/admin/group-budgets stick; a person in no
# group here gets the `default_weekly_token_budget` cap (api.budget). The
# admin groups (JOBTRACKER_ADMIN_GROUPS) have no cap. The internal groups (JOBTRACKER_INTERNAL_GROUPS) start at five
# million tokens a week, a judgment carried over from the first deployment's
# internal tier; an administrator changes it per group.
_GROUP_BUDGET_SEED = [
    *((group, None) for group in sorted(ADMIN_GROUPS)),
    *((group, 5_000_000) for group in sorted(INTERNAL_GROUPS - ADMIN_GROUPS)),
]


_APP_CONFIG_SEED = [(key, spec.default) for key, spec in CONFIG_KEYS.items()]
_APP_CONFIG_DEFAULTS = dict(_APP_CONFIG_SEED)


# Advisory lock key serializing startup `alembic upgrade head` across hosts: on a
# lockstep roll up to four processes can enter it within the same minute.
_SCHEMA_LOCK_KEY = 8_274_113_907_441_002
# 1 s of polling slack is invisible beside a peer's seconds-long migration.
_SCHEMA_LOCK_POLL_SECONDS = 1.0


def init_schema() -> None:
    """Migrate to head, one process at a time across the fleet, then seed
    defaults.

    Wait, never skip: running against a half-migrated schema is wrong.

    Refuses before migrating when the database lacks what the schema needs
    (api.database_requirements). The check runs under the lock: its probe of
    an extension not yet installed, run beside a peer's migration creating
    that extension, would wait for it and then fail on the duplicate."""
    # Poll pg_try_advisory_lock and commit every attempt so neither waiters nor
    # the lock holder keep an open snapshot that blocks CREATE INDEX CONCURRENTLY
    # (reproduced 2026-10-03). The session advisory lock outlives the commit.
    with pool.connection() as conn:
        try_lock = "SELECT pg_try_advisory_lock(%s) AS held"
        while True:
            held = conn.execute(try_lock, (_SCHEMA_LOCK_KEY,)).fetchone() == {"held": True}
            conn.commit()
            if held:
                break
            time.sleep(_SCHEMA_LOCK_POLL_SECONDS)
        try:
            database_requirements.check(DATABASE_URL)
            _migrate()
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_SCHEMA_LOCK_KEY,))
    seed_defaults()


def seed_defaults() -> None:
    """Insert each group budget and app_config key that is missing, in one
    transaction, leaving every existing value as an administrator set it."""
    with transaction(), _connection() as conn, conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO group_budgets (group_name, weekly_token_budget) "
            "VALUES (%s, %s) ON CONFLICT (group_name) DO NOTHING",
            _GROUP_BUDGET_SEED,
        )
        cursor.executemany(
            "INSERT INTO app_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO NOTHING",
            [(key, jsonb(value)) for key, value in _APP_CONFIG_SEED],
        )


def get_config(key: str, default: Any = None) -> Any:
    """Read an app_config key, falling back to its seeded default if unseeded.

    The seed runs after `_migrate()`, so a container that migrates and then dies
    leaves the row absent. A caller's own fallback would then silently turn a
    feature gate off; the seeded value is what a successful seed would have written.
    """
    row = query_one("SELECT value FROM app_config WHERE key = %s", (key,))
    if row:
        return row["value"]
    return _APP_CONFIG_DEFAULTS.get(key, default)


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    from core.paths import PROJECT_ROOT

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")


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
