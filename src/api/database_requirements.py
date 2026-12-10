"""What the application needs of its Postgres, checked before it migrates.

api.schema.init_schema runs this before migrating, so the api and every worker refuse to start
with one message naming each unmet requirement and its fix, instead of
failing inside a migration or, worse, running wrongly. docs/architecture.md,
"Database requirements", states the same list for a person choosing a
database.

The check reads a few catalog rows and probes extension creation inside a
transaction it rolls back, so it writes nothing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import psycopg
from psycopg import sql

logger = logging.getLogger(__name__)

# The oldest major on which every migration applies and the test suite
# passes, measured against the pgvector images for 14 through 18 on
# 2026-12-05. Nothing the code uses needs newer.
MIN_SERVER_MAJOR = 14

# Every extension a migration creates, with the oldest version that has what
# the schema uses. vector: halfvec columns and HNSW indexes over them, both new
# in pgvector 0.7.0. pg_trgm: gin_trgm_ops indexes, in every version.
EXTENSIONS: dict[str, tuple[int, ...]] = {"vector": (0, 7, 0), "pg_trgm": ()}


class DatabaseRequirementsError(RuntimeError):
    pass


@dataclass(frozen=True)
class Extension:
    name: str
    installed: str | None
    available: str | None
    # A trusted extension can be created by any role with CREATE on the
    # database; any other needs a superuser or a provider's equivalent.
    trusted: bool
    # Why CREATE EXTENSION failed when probed, or None: it succeeded, or it
    # was already installed and not probed.
    create_error: str | None


@dataclass(frozen=True)
class Facts:
    server_version_num: int
    database: str
    schema: str | None
    can_create_in_schema: bool
    extensions: tuple[Extension, ...]
    backend_pids: tuple[int, ...]


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text))


def _version_text(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def problems(facts: Facts) -> list[str]:
    """Each unmet requirement as one sentence naming the fix."""
    found: list[str] = []
    major = facts.server_version_num // 10000
    if major < MIN_SERVER_MAJOR:
        found.append(
            f"PostgreSQL {major} is older than the minimum, {MIN_SERVER_MAJOR}: "
            f"upgrade the server to PostgreSQL {MIN_SERVER_MAJOR} or newer."
        )
    if facts.schema is None:
        found.append(
            "No schema on this role's search_path exists, so migrations have "
            "nowhere to create tables: create one or fix search_path."
        )
    elif not facts.can_create_in_schema:
        found.append(
            f'This role cannot create tables in schema "{facts.schema}", which '
            "migrations need (PostgreSQL 15 and later no longer grant CREATE on "
            f'public to everyone): run GRANT CREATE ON SCHEMA "{facts.schema}" '
            "TO this role, or connect as the database owner."
        )
    for ext in facts.extensions:
        minimum = EXTENSIONS[ext.name]
        need = f" {_version_text(minimum)} or newer" if minimum else ""
        if ext.installed is not None:
            if _version(ext.installed) < minimum:
                found.append(
                    f"Extension {ext.name} {ext.installed} is installed, and the "
                    f"schema needs{need}: run ALTER EXTENSION {ext.name} UPDATE "
                    "after installing a newer package on the server."
                )
            continue
        if ext.available is None:
            found.append(
                f"Extension {ext.name} is not installed and the server does not "
                f"offer it: install the {ext.name} package{need} on the server "
                "(on a managed database, choose one that offers it)."
            )
        elif _version(ext.available) < minimum:
            found.append(
                f"Extension {ext.name} is offered only at {ext.available}, and the "
                f"schema needs{need}: install a newer {ext.name} package on the server."
            )
        elif ext.create_error is not None:
            fix = (
                f'run GRANT CREATE ON DATABASE "{facts.database}" TO this role, or '
                f"run CREATE EXTENSION {ext.name} once as a role that has it"
                if ext.trusted
                else f"run CREATE EXTENSION {ext.name} once as a role that may (a "
                "superuser, or on a managed database its administrative role, with "
                "the extension allowed by the provider)"
            )
            found.append(
                f"Extension {ext.name} is not installed and this role cannot create "
                f"it ({ext.create_error}): {fix}."
            )
    if len(set(facts.backend_pids)) > 1:
        found.append(
            "DATABASE_URL goes through a connection pooler in transaction or "
            "statement mode: one connection's statements ran on server processes "
            f"{', '.join(map(str, sorted(set(facts.backend_pids))))}. The "
            "application holds session advisory locks across transactions and "
            "uses prepared statements, so it needs a direct connection or a "
            "pooler in session mode: point DATABASE_URL at the server or at the "
            "pooler's session-mode port."
        )
    return found


def _probe_create(conn: psycopg.Connection, name: str) -> str | None:
    """Whether this role can create the extension: tried in a transaction
    that is always rolled back."""
    try:
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(name)))
    except psycopg.Error as exc:
        return (exc.diag.message_primary or str(exc)).strip()
    return None


def _server_pids(conn: psycopg.Connection, other: psycopg.Connection) -> tuple[int, ...]:
    """The server processes `conn` reaches across three autocommit
    statements, while `other` holds a transaction open over the middle one.

    Connected directly, a client connection is one server process for life, so
    any second pid is a pooler in transaction or statement mode. An idle pooler
    hands the same server back to consecutive statements, which is why `other`
    pins one server for a while: the middle statement must then run elsewhere,
    and the last usually lands on the server `other` just released. The same pid
    throughout proves nothing, so this only ever refuses on evidence."""

    def pid(c: psycopg.Connection) -> int:
        row = c.execute("SELECT pg_backend_pid()").fetchone()
        assert row is not None
        return row[0]

    first = pid(conn)
    with other.transaction():
        pid(other)
        middle = pid(conn)
    return (first, middle, pid(conn))


def inspect(conn: psycopg.Connection, other: psycopg.Connection) -> Facts:
    """Read the facts problems() judges, on two autocommit connections."""
    row = conn.execute(
        "SELECT current_setting('server_version_num')::int, current_database(), "
        "current_schema(), COALESCE(has_schema_privilege(current_schema(), 'CREATE'), false)"
    ).fetchone()
    assert row is not None
    version_num, database, schema, can_create = row
    extensions = []
    for name in EXTENSIONS:
        found = conn.execute(
            "SELECT (SELECT extversion FROM pg_extension WHERE extname = %(n)s), "
            "a.default_version, COALESCE(v.trusted, false) "
            "FROM (SELECT 1) one "
            "LEFT JOIN pg_available_extensions a ON a.name = %(n)s "
            "LEFT JOIN pg_available_extension_versions v "
            "ON v.name = a.name AND v.version = a.default_version",
            {"n": name},
        ).fetchone()
        assert found is not None
        installed, available, trusted = found
        error = None
        if installed is None and available is not None:
            error = _probe_create(conn, name)
        extensions.append(Extension(name, installed, available, bool(trusted), error))
    return Facts(
        version_num,
        database,
        schema,
        bool(can_create),
        tuple(extensions),
        _server_pids(conn, other),
    )


def check(dsn: str) -> None:
    """Refuse to start, with every unmet requirement in one message."""
    with (
        psycopg.connect(dsn, autocommit=True) as conn,
        psycopg.connect(dsn, autocommit=True) as other,
    ):
        facts = inspect(conn, other)
    found = problems(facts)
    if found:
        message = "The database does not meet this application's requirements:\n" + "\n".join(
            f"- {line}" for line in found
        )
        logger.error(message)
        raise DatabaseRequirementsError(message)
