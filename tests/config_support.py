"""Write an app_config value the way an administrator's change leaves it.

The per-test reset reseeds the defaults, so a test that writes a value never
needs to put it back. conftest's set_config fixture returns write_config, for
a test that prefers a fixture to an import.
"""

from __future__ import annotations

from typing import Any

from api import db


def write_config(key: str, value: Any) -> None:
    """Store `value` (any JSON-serialisable value) under `key`."""
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, db.jsonb(value)),
    )
