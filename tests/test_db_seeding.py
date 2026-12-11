"""What a start writes besides the migration: each group's token budget, and
no setting. A setting with no row reads as its registered default."""

from __future__ import annotations

import pytest
from psycopg.errors import NotNullViolation

from api import db, schema


def _budgets() -> dict[str, int | None]:
    rows = db.query("SELECT group_name, weekly_token_budget FROM group_budgets")
    return {r["group_name"]: r["weekly_token_budget"] for r in rows}


def test_seeding_restores_missing_budgets_and_preserves_overrides():
    db.execute("DELETE FROM group_budgets")
    db.execute(
        "INSERT INTO group_budgets (group_name, weekly_token_budget) VALUES ('jobtracker-admins', 123)"
    )
    schema.seed_group_budgets()
    schema.seed_group_budgets()
    assert _budgets() == {**dict(schema._GROUP_BUDGET_SEED), "jobtracker-admins": 123}


def test_a_start_writes_no_setting():
    schema.init_schema()
    assert db.query("SELECT key FROM app_config") == []


def test_seeding_rolls_back_on_failure(monkeypatch):
    db.execute("DELETE FROM group_budgets")
    monkeypatch.setattr(schema, "_GROUP_BUDGET_SEED", [*schema._GROUP_BUDGET_SEED, (None, 1)])
    with pytest.raises(NotNullViolation):
        schema.seed_group_budgets()
    assert _budgets() == {}


def test_seeding_participates_in_caller_transaction():
    db.execute("DELETE FROM group_budgets")
    with pytest.raises(RuntimeError, match="roll back"), db.transaction():
        schema.seed_group_budgets()
        assert _budgets()["jobtracker-admins"] is None
        raise RuntimeError("roll back")
    assert _budgets() == {}
