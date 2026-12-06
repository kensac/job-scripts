"""A migration that adds a column under a prepared `SELECT *`.

psycopg prepares a statement on a connection once it has run five times. When
another connection then adds a column to the table it reads, every later run
of it on that connection fails with "cached plan must not change result
type". In autocommit nothing clears the stale statement, so the connection
fails it for as long as it lives: on 2026-12-06 a worker started before a
roll's migration failed 253 pulls on `SELECT * FROM sources` in 50 seconds,
and each failure put its board into failure back-off.

These run the real failure against the test database, on a pool of one
connection so every statement lands on the connection that prepared it.
"""

from __future__ import annotations

import os
from typing import LiteralString

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from api import db, queue, worker
from core import pool as core_pool
from tasks import runtime as tasks_runtime

TABLE = "stale_plan_probe"
READ = f"SELECT * FROM {TABLE} WHERE id = %s"


def _ddl(sql: LiteralString) -> None:
    """A statement on a connection of its own, as the migrating process runs it."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as other:
        other.execute(sql)


@pytest.fixture
def one_connection(monkeypatch):
    """The pool narrowed to one connection, and a probe table to change."""
    narrow = ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=1,
        kwargs={"row_factory": dict_row},
        open=True,
    )
    monkeypatch.setattr(core_pool, "pool", narrow)
    _ddl(f"DROP TABLE IF EXISTS {TABLE}")
    _ddl(f"CREATE TABLE {TABLE} (id int PRIMARY KEY, name text)")
    _ddl(f"INSERT INTO {TABLE} VALUES (1, 'a')")
    forgotten = []
    real = core_pool._forget_prepared

    def counting(conn):
        forgotten.append(conn)
        real(conn)

    monkeypatch.setattr(core_pool, "_forget_prepared", counting)
    yield forgotten
    narrow.close()
    _ddl(f"DROP TABLE IF EXISTS {TABLE}")


def _prepare(sql: LiteralString = READ) -> None:
    """Run the read past psycopg's prepare threshold on the one connection."""
    with core_pool.pool.connection() as conn:
        for _ in range(conn.prepare_threshold + 2):
            conn.execute(sql, (1,)).fetchall()
        conn.commit()


def test_the_failure_is_real_without_recovery(one_connection):
    """The control: on a bare autocommit connection the stale statement fails
    every time, not once, which is why the worker failed until it restarted."""
    _prepare()
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN added int")
    with core_pool.pool.connection() as conn:
        conn.autocommit = True
        for _ in range(3):
            with pytest.raises(psycopg.errors.FeatureNotSupported) as raised:
                conn.execute(READ, (1,))
            assert core_pool.is_stale_plan(raised.value)
        conn.execute("DEALLOCATE ALL")
        conn.autocommit = False


def test_a_lone_statement_recovers_and_succeeds(one_connection):
    _prepare()
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN added int")

    assert db.query(READ, (1,)) == [{"id": 1, "name": "a", "added": None}]
    assert len(one_connection) == 1, "the stale statement was met and cleared"

    # Every other stale statement on the connection went with it.
    _prepare(f"SELECT * FROM {TABLE} WHERE id = %s AND name IS NOT NULL")
    _prepare()
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN later int")
    assert db.query_one(READ, (1,)) == {"id": 1, "name": "a", "added": None, "later": None}
    assert db.query_one(f"SELECT * FROM {TABLE} WHERE id = %s AND name IS NOT NULL", (1,))
    assert len(one_connection) == 2


def test_a_write_returning_star_recovers_without_writing_twice(one_connection):
    update = f"UPDATE {TABLE} SET name = name || 'x' WHERE id = %s RETURNING *"
    _prepare(update)
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN added int")

    row = db.query_one(update, (1,))
    # Seven runs to prepare it and one more here: the failed run wrote nothing.
    assert row == {"id": 1, "name": "a" + "x" * 8, "added": None}


def test_inside_a_transaction_it_is_raised_and_the_rollback_heals(one_connection):
    """An aborted transaction cannot be resumed from one statement, so the
    error reaches the caller; the rollback leaves the connection clear."""
    _prepare()
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN added int")

    with pytest.raises(psycopg.errors.FeatureNotSupported), db.transaction():
        db.query(READ, (1,))
    assert db.query(READ, (1,)) == [{"id": 1, "name": "a", "added": None}]
    assert one_connection == [], "the rollback cleared it, not a DEALLOCATE"


def test_other_unsupported_features_are_not_a_stale_plan():
    assert not core_pool.is_stale_plan(
        psycopg.errors.FeatureNotSupported("cannot use FOR UPDATE with GROUP BY")
    )
    assert not worker._is_transient(psycopg.errors.FeatureNotSupported("something else"))


@pytest.mark.asyncio
async def test_a_pull_that_meets_it_is_requeued_without_a_failure(one_connection, monkeypatch):
    """The task-level backstop, for a stale statement inside a transaction:
    the pull goes back to pending, its board has no failed pull to back off
    from, and the next run succeeds on the connection the rollback cleared."""
    db.execute("INSERT INTO sources (name, listings_url) VALUES ('stale', 'https://stale.test')")
    runs = []

    async def pull(task_id, payload):
        runs.append(task_id)
        with db.transaction():
            db.query(READ, (1,))

    monkeypatch.setitem(worker.HANDLERS, "ingest_source", pull)
    tid = tasks_runtime.enqueue("ingest_source", {"source": "stale"})
    _prepare()
    _ddl(f"ALTER TABLE {TABLE} ADD COLUMN added int")

    assert await worker.run_once() is True
    row = db.query_one("SELECT status, error FROM tasks WHERE id = %s", (tid,))
    assert row["status"] == "pending" and "transient" in row["error"]
    assert queue.failure_runs(["stale"]) == {}
    assert queue.backing_off(["stale"]) == set()

    assert await worker.run_once() is True
    assert db.query_one("SELECT status FROM tasks WHERE id = %s", (tid,))["status"] == "done"
    assert runs == [tid, tid]
