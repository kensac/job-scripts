"""api.schema.init_schema: the order of a start's database steps, and what a
failure leaves behind.

Every api and worker runs it at start, so its failure handling is what a
fleet roll does when a migration cannot apply: the lock is released for the
next process, nothing is seeded on a half-migrated schema, and the error
reaches the process so it refuses to start.
"""

from __future__ import annotations

import psycopg
import pytest

from api import schema
from core.pool import pool


def _lock_held_by_another_session() -> bool:
    with psycopg.connect(str(pool.conninfo), autocommit=True) as probe:
        free = probe.execute(
            "SELECT pg_try_advisory_lock(%s)", (schema._SCHEMA_LOCK_KEY,)
        ).fetchone() == (True,)
        if free:
            probe.execute("SELECT pg_advisory_unlock(%s)", (schema._SCHEMA_LOCK_KEY,))
    return not free


def _record_steps(monkeypatch, fail: str | None = None) -> list[tuple[str, bool]]:
    """Stand in for the requirements check, the migration and the seed; each
    records its name and whether the schema lock was held while it ran, and
    the one named `fail` raises."""
    steps: list[tuple[str, bool]] = []

    def step(name: str):
        def run(*_args) -> None:
            steps.append((name, _lock_held_by_another_session()))
            if name == fail:
                raise RuntimeError(f"{name} failed")

        return run

    monkeypatch.setattr(schema.database_requirements, "check", step("check"))
    monkeypatch.setattr(schema, "_migrate", step("migrate"))
    monkeypatch.setattr(schema, "seed_group_budgets", step("seed"))
    return steps


def test_requirements_and_migration_run_under_the_lock_and_the_seed_after_it(monkeypatch):
    steps = _record_steps(monkeypatch)
    schema.init_schema()
    assert steps == [("check", True), ("migrate", True), ("seed", False)]
    assert not _lock_held_by_another_session()


def test_a_failed_migration_releases_the_lock_seeds_nothing_and_raises(monkeypatch):
    steps = _record_steps(monkeypatch, fail="migrate")
    with pytest.raises(RuntimeError, match="migrate failed"):
        schema.init_schema()
    assert steps == [("check", True), ("migrate", True)]
    assert not _lock_held_by_another_session()


def test_an_unmet_requirement_stops_the_start_before_migrating(monkeypatch):
    steps = _record_steps(monkeypatch, fail="check")
    with pytest.raises(RuntimeError, match="check failed"):
        schema.init_schema()
    assert steps == [("check", True)]
    assert not _lock_held_by_another_session()
