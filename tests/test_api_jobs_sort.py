from __future__ import annotations

import pytest

from api import db
from api.config_keys.boards import BOARD_DEFAULT_SORT
from api.routers.job_board import default_sort
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.config_support import write_config


def test_the_board_opens_newest_posted_first_then_newest_seen():
    """Two keys, because one is not enough.

    `date_posted` is what a person wants, but a large share of the catalog has
    no `date_posted` at all and every sort here is NULLS LAST, so those would
    sink together into an arbitrary block. `added_at` breaks that tie with the
    next best thing: when we first saw it.
    """
    assert default_sort() == [
        {"key": "date_posted", "dir": "desc"},
        {"key": "added_at", "dir": "desc"},
    ]


def test_a_configured_key_the_board_cannot_sort_by_is_dropped_not_raised():
    """An admin editing this should get a board that ignores the typo, not one
    that 500s: `sorting.clause` looks the key up in `_SORTABLE` and would raise
    on a read path."""
    write_config(
        "board_default_sort", [{"key": "nonsense", "dir": "desc"}, {"key": "company", "dir": "asc"}]
    )
    try:
        assert default_sort() == [{"key": "company", "dir": "asc"}]
    finally:
        db.execute("DELETE FROM app_config WHERE key = 'board_default_sort'")


def test_a_default_of_nothing_usable_still_orders_the_board():
    write_config("board_default_sort", [{"key": "nonsense", "dir": "desc"}])
    try:
        assert default_sort() == [{"key": "added_at", "dir": "desc"}]
    finally:
        db.execute("DELETE FROM app_config WHERE key = 'board_default_sort'")


def test_a_stored_order_its_type_refuses_raises_rather_than_reading_as_descending():
    """Before the typed read, an entry with a direction other than "asc" read
    as "desc" and an entry that was not an object was skipped. The registry
    refuses both on save, so only a row edited by hand holds one, and the
    read now says so instead of ordering the board by a guess."""
    write_config(BOARD_DEFAULT_SORT.key, [{"key": "company", "dir": "ASC"}])
    with pytest.raises(ValueError):
        default_sort()


def test_the_board_reports_the_sort_it_applied(client, user_headers):
    """`sorts` is what the page renders its header state from, so an unasked
    sort has to come back named rather than silently applied."""
    body = client.get("/v1/user/jobs?limit=1", headers=user_headers).json()

    assert body["sorts"] == [
        {"key": "date_posted", "dir": "desc"},
        {"key": "added_at", "dir": "desc"},
    ]


def test_an_explicit_sort_still_wins(client, user_headers):
    body = client.get("/v1/user/jobs?limit=1&sort=company&dir=asc", headers=user_headers).json()

    assert body["sorts"] == [{"key": "company", "dir": "asc"}]
