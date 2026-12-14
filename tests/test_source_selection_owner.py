"""Source selection has one owner: api.sources.selection.

Writes to user_sources, managed_board_sources and source_groups were spread
over four routers and the dev seed, each with its own transaction shape. A
person's sources are read through the view user_source_set, never the picks
table alone, or a followed bundle would not reach them.
"""

from __future__ import annotations

import pytest

from api import db
from api.problem import refusal_of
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


def test_joining_and_leaving_a_bundle_say_whether_they_changed_the_follow():
    uid = make_user()
    for name in ("a", "b"):
        make_source(name)
    selection.save_group("g", ["a", "b"], "", None)

    assert selection.join_group(uid, "g", only=False) is True
    assert selection.join_group(uid, "g", only=False) is False
    # Leaving keeps what the bundle reached as picks, so nothing is lost now
    # and a member added later does not arrive.
    assert selection.leave_group(uid, "g") is True
    assert selection.followed(uid) == set()
    assert _held(uid) == _picks(uid) == ["a", "b"]
    make_source("c")
    selection.save_group("g", ["a", "b", "c"], None, None)
    assert _held(uid) == ["a", "b"]
    assert selection.leave_group(uid, "g") is False


def _refusal(excinfo) -> tuple[str, str]:
    problem = refusal_of(excinfo.value)
    assert problem is not None
    return problem.code, problem.message


def test_the_checks_refuse_what_the_page_refuses():
    uid = make_user()
    make_source("on")
    make_source("off", active=False)
    selection.save_group("open", ["on"], "", None)
    selection.save_group("hidden", ["on"], "", False)

    with pytest.raises(Exception) as unknown:
        selection.check_groups(["open", "nope"], ["gone"])
    assert _refusal(unknown) == ("NOT_FOUND", "unknown bundles: ['gone', 'nope']")
    with pytest.raises(Exception) as hidden:
        selection.check_groups(["hidden"], [])
    assert _refusal(hidden) == ("NOT_FOUND", "switched off, cannot follow: ['hidden']")
    # Leaving a switched-off bundle is allowed: a follower may still hold it.
    selection.check_groups(["open"], ["hidden"])

    with pytest.raises(Exception) as missing:
        selection.check_sources(uid, ["on", "ghost"], ["on"])
    assert _refusal(missing) == ("UNKNOWN_SOURCE", "unknown sources: ['ghost']")
    with pytest.raises(Exception) as off:
        selection.check_sources(uid, ["off"], ["off"])
    assert _refusal(off) == ("SOURCE_INACTIVE", "switched off, cannot subscribe: ['off']")
    # Dropping a switched-off board, or keeping one already held, is allowed.
    selection.check_sources(uid, ["off"], [])
    selection.replace(uid, ["off"])
    selection.check_sources(uid, ["off"], ["off"])


def _edit_fixture() -> int:
    """A person who follows `old` (a, b) and picked `solo`, with `new`
    (b, c) on offer."""
    uid = make_user()
    for name in ("a", "b", "c", "solo", "spare"):
        make_source(name)
    selection.save_group("old", ["a", "b"], "", None)
    selection.save_group("new", ["b", "c"], "", None)
    selection.join_group(uid, "old", only=False)
    selection.change(uid, ["solo"], [])
    return uid


def test_an_edit_previews_what_it_would_do_then_does_it():
    uid = _edit_fixture()
    request = {"follow": ["new"], "unfollow": ["old"], "add": ["spare"], "remove": ["a"]}

    preview = selection.edit(uid, **request, apply=False)

    # Leaving `old` keeps a and b as picks; dropping a loses it; following
    # `new` brings c; spare is picked.
    expected = selection.Edit(
        followed=["new"], unfollowed=["old"], gained=["c", "spare"], lost=["a"]
    )
    assert preview == expected
    assert selection.followed(uid) == {"old"}
    assert _held(uid) == ["a", "b", "solo"]

    assert selection.edit(uid, **request, apply=True) == expected
    assert selection.followed(uid) == {"new"}
    assert _held(uid) == ["b", "c", "solo", "spare"]
    # Run again, it changes nothing and says so.
    assert selection.edit(uid, **request, apply=True) == selection.Edit([], [], [], [])


def test_an_edit_that_drops_a_board_of_a_followed_bundle_leaves_it():
    uid = _edit_fixture()

    change = selection.edit(uid, remove=["a"], apply=True)

    assert change == selection.Edit(followed=[], unfollowed=["old"], gained=[], lost=["a"])
    assert _picks(uid) == ["b", "solo"]


@pytest.mark.parametrize(
    ("request_", "code"),
    [
        ({"follow": ["missing"]}, "NOT_FOUND"),
        ({"unfollow": ["missing"]}, "NOT_FOUND"),
        ({"follow": ["new"], "add": ["ghost"]}, "UNKNOWN_SOURCE"),
        ({"follow": ["new"], "unfollow": ["new"]}, "CONFLICTING_BUNDLES"),
    ],
)
def test_a_refused_edit_writes_nothing(request_, code):
    uid = _edit_fixture()
    before = (_held(uid), _picks(uid), selection.followed(uid))

    with pytest.raises(Exception) as refused:
        selection.edit(uid, **request_, apply=True)

    assert _refusal(refused)[0] == code
    assert (_held(uid), _picks(uid), selection.followed(uid)) == before
