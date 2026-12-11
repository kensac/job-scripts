"""Schema changes to busy tables retry short lock attempts instead of
queueing behind a long transaction (core.migration_locks)."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from core.migration_locks import HOT_TABLES, LockUnavailable, run_locked

ROOT = Path(__file__).absolute().parents[1]

# The last revision before every migration had to take a busy table's lock
# through run_locked. Revisions up to it are applied everywhere and frozen.
RULE_STARTS_AFTER = "60bcde04560f"

_HOT = "|".join(HOT_TABLES)
# What takes a lock on a table that queues its writers: alembic operations
# naming the table, and SQL that alters it, puts a trigger on it, locks it or
# builds a plain index on it. A concurrent index build takes a lock that
# writers do not queue behind, and follows its own rule (migrations.md).
_LOCKING = (
    re.compile(
        r"op\.(?:add_column|drop_column|alter_column|create_foreign_key|create_check_constraint"
        r"|create_unique_constraint|drop_constraint|create_index|drop_index|rename_table)"
        rf"\([^)]*[\"'](?:{_HOT})[\"']",
        re.S,
    ),
    re.compile(
        rf"(?is)(?:ALTER\s+TABLE(?:\s+ONLY)?|LOCK\s+TABLE|TRIGGER\b[^;]*?\bON|"
        rf"CREATE\s+(?:UNIQUE\s+)?INDEX(?!\s+CONCURRENTLY)[^;]*?\bON)\s+(?:{_HOT})\b"
    ),
)


def _takes_busy_lock(source: str) -> bool:
    if "postgresql_concurrently=True" in source or "CONCURRENTLY" in source:
        source = re.sub(
            r"(?is)op\.create_index\([^)]*postgresql_concurrently=True[^)]*\)", "", source
        )
        source = re.sub(r"(?is)(CREATE|DROP)\s+(UNIQUE\s+)?INDEX\s+CONCURRENTLY[^;\"]*", "", source)
    return any(pattern.search(source) for pattern in _LOCKING)


def _revisions_under_the_rule() -> list[Path]:
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    found = []
    for revision in script.walk_revisions():
        if revision.revision == RULE_STARTS_AFTER:
            return found
        found.append(Path(revision.path))
    raise AssertionError(f"{RULE_STARTS_AFTER} is not an ancestor of head")


def test_every_new_migration_takes_a_busy_tables_lock_through_run_locked():
    offenders = [
        path.name
        for path in _revisions_under_the_rule()
        if _takes_busy_lock(path.read_text()) and "run_locked" not in path.read_text()
    ]
    assert offenders == [], (
        f"These migrations lock a busy table without core.migration_locks.run_locked: {offenders}"
    )


def test_the_check_recognises_the_migrations_it_is_for():
    """Older migrations that put triggers on or alter a busy table, written
    before the rule, are what the check must catch."""
    versions = ROOT / "alembic" / "versions"
    assert _takes_busy_lock((versions / "d4428913f75e_ledger_rollup_tables.py").read_text())
    assert _takes_busy_lock('op.add_column("listings", sa.Column("x", sa.Text()))')
    assert _takes_busy_lock("op.execute('ALTER TABLE tasks ADD COLUMN x text')")
    assert not _takes_busy_lock(
        'op.create_index("i", "jobs", ["url"], postgresql_concurrently=True, if_not_exists=True)'
    )
    assert not _takes_busy_lock('op.create_table("payload_collection_marks")')


def _connect(**kwargs) -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], **kwargs)


def test_a_held_table_is_retried_until_it_is_free(caplog):
    caplog.set_level(logging.INFO, logger="core.migration_locks")
    with _connect() as writer, _connect(autocommit=True) as migrating:
        # A pull's upsert holds ROW EXCLUSIVE until it commits.
        writer.execute("LOCK TABLE listings IN ROW EXCLUSIVE MODE")
        holder = writer.info.backend_pid
        waits: list[float] = []

        def wait(seconds: float) -> None:
            waits.append(seconds)
            if len(waits) == 2:
                writer.rollback()

        attempts = run_locked(
            migrating,
            ["LOCK TABLE listings IN SHARE ROW EXCLUSIVE MODE"],
            tables=["listings"],
            attempt_timeout_ms=100,
            sleep=wait,
        )
    assert attempts == 3
    # Backoff doubles from a second.
    assert waits[1] > waits[0] > 0
    assert f"pid {holder}" in caplog.text


def test_a_table_held_past_the_budget_fails_naming_the_holder():
    with _connect() as writer, _connect(autocommit=True) as migrating:
        writer.execute("LOCK TABLE tasks IN ROW EXCLUSIVE MODE")
        with pytest.raises(LockUnavailable, match=f"pid {writer.info.backend_pid}"):
            run_locked(
                migrating,
                ["LOCK TABLE tasks IN SHARE ROW EXCLUSIVE MODE"],
                tables=["tasks"],
                budget_seconds=0,
                attempt_timeout_ms=100,
            )
        # Nothing was left waiting: the writer can still take a lock that
        # would queue behind a waiting SHARE ROW EXCLUSIVE.
        writer.execute("SET LOCAL lock_timeout = '1s'")
        writer.execute("LOCK TABLE tasks IN ROW EXCLUSIVE MODE")


def test_each_attempt_is_its_own_transaction():
    with _connect() as conn, pytest.raises(RuntimeError, match="autocommit"):
        run_locked(conn, ["SELECT 1"], tables=["tasks"])
