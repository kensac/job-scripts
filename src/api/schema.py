"""The database brought to this release at startup.

The api and every worker call init_schema before anything else touches the
database: it checks the database offers what the schema needs, migrates to
head one process at a time across the fleet, then seeds each group's token
budget (api.budget.groups, which owns them). Settings are not seeded: a
setting with no app_config row reads as its registered default
(api.config_types.ConfigKey.read), so a row is an administrator's value. The
test suite provisions its database the same way, and its reset reseeds with
api.budget.groups.seed.
"""

from __future__ import annotations

import time

from alembic import command
from alembic.config import Config

from api import database_requirements
from api.budget import groups
from core.paths import PROJECT_ROOT
from core.pool import DATABASE_URL, pool

# Advisory lock key serializing startup `alembic upgrade head` across hosts: on a
# lockstep roll up to four processes can enter it within the same minute.
_SCHEMA_LOCK_KEY = 8_274_113_907_441_002
# 1 s of polling slack is invisible beside a peer's seconds-long migration.
_SCHEMA_LOCK_POLL_SECONDS = 1.0


def init_schema() -> None:
    """Migrate to head, one process at a time across the fleet, then seed
    the group budgets.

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
    groups.seed()


def _migrate() -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")
