"""What each group may spend on the instance's keys: the one writer of
`group_budgets`.

A row is a group's weekly owner-key token budget and the models it may run.
A null budget is uncapped and null models is every model in the catalog;
both are answers, not unset values. A person in no group with a row gets the
`default_weekly_token_budget` cap instead (`api.budget.entitlements`, which
reads these rows). The start seeds the configured groups (`seed`, called by
`api.schema.init_schema`); an administrator changes them on the people page.
"""

from __future__ import annotations

from api import db, model_choice
from api.identity import ADMIN_GROUPS, INTERNAL_GROUPS

# The budgets a start puts in place where a group has none. Seeded with ON
# CONFLICT DO NOTHING so an administrator's edit sticks. The admin groups
# (JOBTRACKER_ADMIN_GROUPS) have no cap. The internal groups
# (JOBTRACKER_INTERNAL_GROUPS) start at five million tokens a week, a
# judgment carried over from the first deployment's internal tier; an
# administrator changes it per group.
SEED: list[tuple[str, int | None]] = [
    *((group, None) for group in sorted(ADMIN_GROUPS)),
    *((group, 5_000_000) for group in sorted(INTERNAL_GROUPS - ADMIN_GROUPS)),
]


class UnknownModels(ValueError):
    """A group allowed models the server cannot run."""

    def __init__(self, models: list[str]):
        self.models = models
        super().__init__(f"unknown models: {models}")


def catalog_models() -> list[str]:
    """Every model the server can run, by name: what a group may be allowed."""
    return sorted(m["model"] for models in model_choice.MODEL_CATALOG.values() for m in models)


def seed() -> None:
    """Insert each seeded budget that is missing, in one transaction, leaving
    every existing budget as an administrator set it."""
    with db.transaction():
        db.executemany(
            "INSERT INTO group_budgets (group_name, weekly_token_budget) "
            "VALUES (%s, %s) ON CONFLICT (group_name) DO NOTHING",
            SEED,
        )


def set_budget(
    group_name: str, *, weekly_token_budget: int | None, allowed_models: list[str] | None
) -> None:
    """Set a group's budget and models, replacing what it had. Raises
    UnknownModels, writing nothing, when a model is not in the catalog."""
    if allowed_models is not None:
        known = set(catalog_models())
        unknown = [m for m in allowed_models if m not in known]
        if unknown:
            raise UnknownModels(unknown)
    db.execute(
        """
        INSERT INTO group_budgets (group_name, weekly_token_budget, allowed_models)
        VALUES (%s, %s, %s)
        ON CONFLICT (group_name) DO UPDATE SET
            weekly_token_budget = EXCLUDED.weekly_token_budget,
            allowed_models = EXCLUDED.allowed_models
        """,
        (group_name, weekly_token_budget, allowed_models),
    )


def delete_budget(group_name: str) -> None:
    """Remove a group's budget, so its members fall back to the instance
    default unless another of their groups has one."""
    db.execute("DELETE FROM group_budgets WHERE group_name = %s", (group_name,))
