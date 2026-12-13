"""Persisted application setting registry, its one writer, and group access
policy.

Code reads a setting through its constant in api.config_keys
(`SESSION_DAYS.read()`); CONFIG_KEYS is every setting by key, for the admin
page and a read by a name held as data (`CONFIG_KEYS[name].read()`).
`set_value` is the only write of `app_config` and `app_config_changes`.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import JsonValue

from api import db
from api.config_keys import (
    access,
    applications,
    boards,
    catalog,
    embeddings,
    extension,
    fetching,
    fleet,
    health,
    instance,
    mail,
)
from api.config_types import ConfigKey

logger = logging.getLogger(__name__)
ALL_GROUPS = "*"

_CONFIG_KEYS_BY_SECTION: dict[str, dict[str, ConfigKey[Any]]] = {
    "Instance": instance.CONFIG_KEYS,
    "Boards": boards.CONFIG_KEYS,
    "Extension": extension.CONFIG_KEYS,
    "Access": access.CONFIG_KEYS,
    "Fetching": fetching.CONFIG_KEYS,
    "Health": health.CONFIG_KEYS,
    "Catalog": catalog.CONFIG_KEYS,
    "Applications": applications.CONFIG_KEYS,
    "Mail": mail.CONFIG_KEYS,
    "Embeddings": embeddings.CONFIG_KEYS,
    "Fleet": fleet.CONFIG_KEYS,
}

CONFIG_KEYS: dict[str, ConfigKey[Any]] = {
    key: spec
    for section_keys in _CONFIG_KEYS_BY_SECTION.values()
    for key, spec in section_keys.items()
}


def group_access_allowed(setting: ConfigKey[list[str]], groups: list[str]) -> bool:
    """Whether a person in these groups passes a group policy setting. A
    stored value that no longer validates refuses everyone."""
    if setting.kind != "groups":
        raise ValueError(f"{setting.key} is not a group policy")
    try:
        allowed = setting.read()
    except ValueError:
        logger.warning("%s has invalid group configuration, refusing access", setting.key)
        return False
    return ALL_GROUPS in allowed or any(group in allowed for group in groups)


def set_value(setting: ConfigKey[Any], value: JsonValue, *, actor_user_id: int) -> JsonValue:
    """Store an administrator's value for `setting` and record the change.

    Validates first, raising ValueError on a value the key refuses, and
    returns the value as stored, which a spec may have normalised. In one
    transaction it locks the key (even before its first row exists, so two
    concurrent saves each record their actual predecessor rather than the
    same stale one), appends an `app_config_changes` row with the old value
    and the actor, then upserts `app_config`. Saving the value already stored
    writes nothing."""
    value = setting.validate(value)
    key = setting.key
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('app_config:' || %s, 0))", (key,))
        old = db.query_one("SELECT value FROM app_config WHERE key = %s FOR UPDATE", (key,))
        if old is None or old["value"] != value:
            db.execute(
                "INSERT INTO app_config_changes "
                "(key, old_value, new_value, old_value_present, actor_user_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    key,
                    db.jsonb(old["value"] if old else None),
                    db.jsonb(value),
                    old is not None,
                    actor_user_id,
                ),
            )
            db.execute(
                "INSERT INTO app_config (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, db.jsonb(value)),
            )
    return value
