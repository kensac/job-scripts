"""A setting reads the same whether or not the seed ran, and every read is
one query of its row.

The seed runs after the migration (api.schema), in a separate transaction and
outside the advisory lock, so a container that migrates and then dies leaves
alembic reporting head with the row absent. A caller's own fallback would
then silently win. For a feature gate that reads as "the feature did not
ship": no error, no exception, nothing a health check can see, and
indistinguishable from a deploy that never happened. So ConfigKey.read falls
back to the registered default, which is what the seed would have written.
"""

from __future__ import annotations

from typing import Any

import pytest

from api import db, oauth
from api.config import CONFIG_KEYS, legacy_get_config
from api.config_keys.access import GMAIL_CONNECT_GROUPS, SESSION_DAYS
from api.config_keys.extension import EXTENSION_POLICY, ExtensionPolicy
from api.config_types import ConfigKey, by_key
from tests.config_support import write_config


def _clear(key: str) -> None:
    db.execute("DELETE FROM app_config WHERE key = %s", (key,))


def test_seeded_key_falls_back_to_its_seeded_value():
    _clear(GMAIL_CONNECT_GROUPS.key)
    assert GMAIL_CONNECT_GROUPS.read() == ["*"]


def test_stored_value_still_wins_over_the_seed():
    """Seeding is a default, not an override. Widening the gate through the
    admin endpoint must survive."""
    write_config(GMAIL_CONNECT_GROUPS.key, ["everyone"])
    assert GMAIL_CONNECT_GROUPS.read() == ["everyone"]


def test_the_gate_holds_when_the_seed_never_ran():
    """The end-to-end consequence: an admin keeps access to a feature whose
    config row is missing, rather than the feature silently not existing."""
    _clear(GMAIL_CONNECT_GROUPS.key)
    assert oauth.connect_allowed(["jobtracker-admins"]) is True
    assert oauth.connect_allowed([]) is True


def test_a_read_is_its_value_type():
    """A record reads as its model and a number as a number, so a caller
    neither casts nor validates what the registry already declares."""
    write_config(SESSION_DAYS.key, 9)
    assert SESSION_DAYS.read() == 9
    _clear(EXTENSION_POLICY.key)
    assert EXTENSION_POLICY.read() == ExtensionPolicy()


@pytest.mark.parametrize("key", sorted(CONFIG_KEYS))
def test_every_seeded_value_and_default_reads(key):
    """Each seeded row, and each default with no row, reads as its type: a
    read never refuses what the seed writes."""
    setting = CONFIG_KEYS[key]
    seeded = setting.read()
    _clear(key)
    assert setting.read() == seeded


def test_a_read_is_one_query_of_its_row_and_nothing_is_cached(monkeypatch):
    """The same statement db.get_config ran before reads moved to the
    registry, on every read: a save applies on the next read."""
    statements: list[tuple[str, Any]] = []
    query_one = db.query_one

    def recording(sql: str, params: Any = None) -> dict[str, Any] | None:
        statements.append((sql, params))
        return query_one(sql, params)

    monkeypatch.setattr(db, "query_one", recording)
    write_config(SESSION_DAYS.key, 3)
    assert SESSION_DAYS.read() == 3
    write_config(SESSION_DAYS.key, 4)
    assert SESSION_DAYS.read() == 4
    assert statements == [("SELECT value FROM app_config WHERE key = %s", ("session_days",))] * 2


def test_a_read_sees_the_open_transaction():
    """A read inside a transaction sees that transaction's own write, as every
    db helper does."""
    with db.transaction():
        write_config(SESSION_DAYS.key, 5)
        assert SESSION_DAYS.read() == 5


def test_a_stored_value_that_no_longer_validates_is_refused_on_read():
    write_config(SESSION_DAYS.key, "thirty")
    with pytest.raises(ValueError):
        SESSION_DAYS.read()


def test_the_legacy_read_returns_the_stored_json_or_the_default():
    """legacy_get_config is the conversion's stand-in for db.get_config and
    returns exactly what it did: the row's JSON, the registered default with
    no row, and None for a name the registry does not hold."""
    write_config(GMAIL_CONNECT_GROUPS.key, ["everyone"])
    assert legacy_get_config(GMAIL_CONNECT_GROUPS.key) == ["everyone"]
    _clear(GMAIL_CONNECT_GROUPS.key)
    assert legacy_get_config(GMAIL_CONNECT_GROUPS.key) == ["*"]
    _clear("no_such_config_key")
    assert legacy_get_config("no_such_config_key") is None


def test_a_setting_is_declared_once():
    first = ConfigKey[int](key="twice", default=1, value_type=int, help="One.")
    second = ConfigKey[int](key="twice", default=2, value_type=int, help="Two.")
    with pytest.raises(ValueError, match="declared twice"):
        by_key(first, second)
