"""The database brought to this release at startup.

The api and every worker call init_schema before anything else touches the
database: it checks the database offers what the schema needs, migrates to
head one process at a time across the fleet, then seeds the rows a fresh
database needs (each group's token budget and each registered setting's
default). The test suite provisions its database the same way, and its reset
reseeds with seed_defaults.
"""

from __future__ import annotations

import time

from alembic import command
from alembic.config import Config

from api import database_requirements
from api.config import CONFIG_KEYS
from api.db import jsonb
from api.identity import ADMIN_GROUPS, INTERNAL_GROUPS
from core.paths import PROJECT_ROOT
from core.pool import DATABASE_URL, connection, pool, transaction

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
    with transaction(), connection() as conn, conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO group_budgets (group_name, weekly_token_budget) "
            "VALUES (%s, %s) ON CONFLICT (group_name) DO NOTHING",
            _GROUP_BUDGET_SEED,
        )
        cursor.executemany(
            "INSERT INTO app_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO NOTHING",
            [(key, jsonb(value)) for key, value in _APP_CONFIG_SEED],
        )


def _migrate() -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")
