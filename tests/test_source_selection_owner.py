"""Source selection has one owner: api.sources.selection.

Writes to user_sources, managed_board_sources and source_groups were spread
over four routers and the dev seed, each with its own transaction shape. A
person's sources are read through the view user_source_set, never the picks
table alone, or a followed bundle would not reach them.
"""

from __future__ import annotations

from api import db
from api.sources import selection
from tests.factories.sources import make_source
from tests.factories.users import make_user


def _held(uid: int) -> list[str]:
    return selection.held(uid)


def _picks(uid: int) -> list[str]:
    return [
        r["source"]
        for r in db.query(
            "SELECT source FROM user_sources WHERE user_id = %s ORDER BY source", (uid,)
        )
    ]


def test_change_join_replace_and_forget():
    uid = make_user()
    for name, active in (("a", True), ("b", True), ("off", False)):
        make_source(name, active=active)
    selection.replace(uid, ["off", "a"])

    assert selection.change(uid, ["b", "a"], ["a", "off"]) == (["b"], ["off"])
    assert _held(uid) == ["a", "b"]

    selection.replace(uid, ["off", "a"])
    selection.save_group("gb", ["b"], "", None)
    selection.save_group("ga", ["a"], "", None)
    # "Only these" keeps a held board that is switched off.
    selection.join_group(uid, "gb", only=True)
    assert _held(uid) == ["b", "off"]
    selection.join_group(uid, "ga", only=False)
    assert _held(uid) == ["a", "b", "off"]

    selection.save_group("g", ["a", "b"], "bundle", None)
    assert selection.save_group("g", None, None, False)["members"] == ["a", "b"]
    selection.forget_source("a")
    assert _held(uid) == ["b", "off"]
    assert db.query_one("SELECT members FROM source_groups WHERE name = 'g'") == {"members": ["b"]}
    assert selection.delete_group("g")
    assert not selection.delete_group("g")


def test_a_followed_bundle_reaches_members_added_later():
    uid = make_user()
    for name, active in (("a", True), ("b", True), ("c", True), ("off", False), ("solo", True)):
        make_source(name, active=active)
    selection.save_group("g", ["a", "off"], "", None)
    selection.change(uid, ["solo"], [])
    selection.join_group(uid, "g", only=False)
    assert selection.followed(uid) == {"g"}

    # A member added later, and one switched on later, reach the follower.
    selection.save_group("g", ["a", "b", "off"], None, None)
    assert _held(uid) == ["a", "b", "solo"]
    db.execute("UPDATE sources SET active = true WHERE name = 'off'")
    assert _held(uid) == ["a", "b", "off", "solo"]
    db.execute("UPDATE sources SET active = false WHERE name = 'off'")

    # Leaving one board leaves the bundle and keeps the rest as picks, so
    # the next member added does not arrive.
    assert selection.change(uid, [], ["b"]) == ([], ["b"])
    assert selection.followed(uid) == set()
    assert _held(uid) == ["a", "solo"]
    selection.save_group("g", ["a", "b", "c", "off"], None, None)
    assert _held(uid) == ["a", "solo"]

    # A deleted bundle leaves its followers what it reached.
    selection.join_group(uid, "g", only=False)
    assert _held(uid) == ["a", "b", "c", "solo"]
    assert selection.delete_group("g")
    assert selection.followed(uid) == set()
    assert _held(uid) == _picks(uid) == ["a", "b", "c", "solo"]

    # Saving an exact set ends every follow.
    selection.save_group("h", ["a"], "", None)
    selection.join_group(uid, "h", only=True)
    selection.replace(uid, ["c"])
    assert selection.followed(uid) == set()
    assert _held(uid) == ["c"]


def test_adding_to_a_bundle_creates_it_once_and_appends_only_new_members():
    for name in ("a", "b", "c"):
        make_source(name)

    first = selection.add_to_group("fresh", ["b", "a", "b"], "made here")
    again = selection.add_to_group("fresh", ["c", "a"], "not used")

    assert (first.created, first.added) == (True, ["b", "a"])
    assert (again.created, again.added) == (False, ["c"])
    row = db.query_one("SELECT members, description FROM source_groups WHERE name = 'fresh'")
    assert row == {"members": ["b", "a", "c"], "description": "made here"}
