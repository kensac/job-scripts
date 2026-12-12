"""A setting with no row reads as its registered default, and every read is
one query of its row.

Nothing writes a row for a default (api.schema seeds no setting), so a row is
an administrator's value and the registered default is the one fallback. A
caller's own fallback would silently win where no administrator set the key.
For a feature gate that reads as "the feature did not ship": no error, no
exception, nothing a health check can see, and indistinguishable from a
deploy that never happened.
"""

from __future__ import annotations

from typing import Any

import pytest

from api import db
from api.config import CONFIG_KEYS
from api.config_keys.access import GMAIL_CONNECT_GROUPS, SESSION_DAYS
from api.config_keys.extension import EXTENSION_POLICY, ExtensionPolicy
from api.config_types import ConfigKey, by_key
from api.oauth.provider import connect_allowed
from tests.config_support import write_config


def test_a_key_with_no_row_reads_its_registered_default():
    assert GMAIL_CONNECT_GROUPS.read() == ["*"]


def test_a_stored_value_wins_over_the_default():
    """A row is an override. Widening the gate through the admin endpoint
    must survive."""
    write_config(GMAIL_CONNECT_GROUPS.key, ["everyone"])
    assert GMAIL_CONNECT_GROUPS.read() == ["everyone"]


def test_the_gate_holds_with_no_row():
    """The end-to-end consequence: an admin keeps access to a feature no
    administrator has configured, rather than the feature silently not
    existing."""
    assert connect_allowed(["jobtracker-admins"]) is True
    assert connect_allowed([]) is True


def test_a_read_is_its_value_type():
    """A record reads as its model and a number as a number, so a caller
    neither casts nor validates what the registry already declares."""
    write_config(SESSION_DAYS.key, 9)
    assert SESSION_DAYS.read() == 9
    assert EXTENSION_POLICY.read() == ExtensionPolicy()


@pytest.mark.parametrize("key", sorted(CONFIG_KEYS))
def test_every_default_reads_the_same_with_and_without_a_row(key):
    """Each default reads as its type with no row, and the same once stored,
    as saving the default leaves it (and as the rows an earlier release
    seeded hold it)."""
    setting = CONFIG_KEYS[key]
    unstored = setting.read()
    write_config(key, setting.default)
    assert setting.read() == unstored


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


def test_a_setting_is_declared_once():
    first = ConfigKey[int](key="twice", default=1, value_type=int, help="One.")
    second = ConfigKey[int](key="twice", default=2, value_type=int, help="Two.")
    with pytest.raises(ValueError, match="declared twice"):
        by_key(first, second)
