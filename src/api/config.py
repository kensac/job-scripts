"""Persisted application setting registry and group access policy.

Code reads a setting through its constant in api.config_keys
(`SESSION_DAYS.read()`); CONFIG_KEYS is every setting by key, for the seed,
the admin page and a read by a name held as data (`CONFIG_KEYS[name].read()`).
"""

from __future__ import annotations

import logging
from typing import Any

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


def legacy_get_config(key: str) -> Any:
    """TEMPORARY, for the WP-B conversion only; never call it in new code.

    The stored JSON of a setting named by a string, or its registered default
    when the row is absent (None for an unregistered name): exactly what
    db.get_config returned before reads moved to the registry. Each call site
    becomes a read of its constant (`SESSION_DAYS.read()`, see "settings" in
    docs/agents/layers.md), and the change that converts the last one deletes
    this function."""
    row = db.query_one("SELECT value FROM app_config WHERE key = %s", (key,))
    if row is not None:
        return row["value"]
    setting = CONFIG_KEYS.get(key)
    return None if setting is None else setting.default
