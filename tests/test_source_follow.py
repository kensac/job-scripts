"""The selection command (python -m api.source_follow): it finds the person
by id or email, edits their selection through api.sources.selection.edit,
prints one line per change and a JSON summary, keeps nothing in a preview,
and refuses an unknown person, bundle or source before writing anything."""

from __future__ import annotations

import json
import sys

import pytest

from api import db, source_follow
from api.accounts import users
from api.sources import selection
from tests.factories.sources import make_source
from tests.factories.users import make_user


@pytest.fixture
def person() -> int:
    """Follows `old` (a, b) and picked `solo`; `new` (b, c) is on offer."""
    uid = make_user(email="Follower@Example.test")
    for name in ("a", "b", "c", "solo"):
        make_source(name)
    selection.save_group("old", ["a", "b"], "", None)
    selection.save_group("new", ["b", "c"], "", None)
    selection.join_group(uid, "old", only=False)
    selection.change(uid, ["solo"], [])
    return uid


def _run(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["source_follow", *args])
    # The command closes the pool it ran on; the suite still needs it.
    monkeypatch.setattr(db.pool, "close", lambda: None)
    return source_follow.main()


def _state(uid: int) -> tuple[list[str], set[str]]:
    return selection.held(uid), selection.followed(uid)


def _recomputes(uid: int) -> int:
    row = db.query_one(
        "SELECT count(*) AS n FROM tasks WHERE kind = 'recompute_board' "
        "AND (payload->>'user_id')::bigint = %s",
        (uid,),
    )
    assert row is not None
    return row["n"]


def test_the_command_previews_then_applies_one_line_per_change(monkeypatch, capsys, person):
    request = ["--follow", "new", "--unfollow", "old", "--remove", "a"]
    before = _state(person)

    assert _run(monkeypatch, "--user", "follower@example.test", *request, "--dry-run") == 0

    *lines, summary = capsys.readouterr().out.splitlines()
    assert lines == [
        "would_follow\tbundle\tnew",
        "would_unfollow\tbundle\told",
        "would_gain\tsource\tc",
        "would_lose\tsource\ta",
    ]
    assert json.loads(summary) == {
        "applied": False,
        "user": person,
        "followed": ["new"],
        "unfollowed": ["old"],
        "gained": ["c"],
        "lost": ["a"],
    }
    assert _state(person) == before
    assert _recomputes(person) == 0

    assert _run(monkeypatch, "--user", str(person), *request) == 0

    *lines, summary = capsys.readouterr().out.splitlines()
    assert lines == [
        "followed\tbundle\tnew",
        "unfollowed\tbundle\told",
        "gained\tsource\tc",
        "lost\tsource\ta",
    ]
    assert json.loads(summary)["applied"] is True
    assert _state(person) == (["b", "c", "solo"], {"new"})
    assert _recomputes(person) == 1


def test_picks_one_by_one(monkeypatch, capsys, person):
    make_source("spare")

    assert _run(monkeypatch, "--user", str(person), "--add", "spare", "--remove", "solo") == 0

    assert capsys.readouterr().out.splitlines()[:-1] == [
        "gained\tsource\tspare",
        "lost\tsource\tsolo",
    ]
    assert _state(person) == (["a", "b", "spare"], {"old"})


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["--user", "nobody@example.test", "--follow", "new"], "no account has the id or email"),
        (["--user", "999999999", "--follow", "new"], "no account has the id or email"),
        (["--follow", "missing"], "refused:NOT_FOUND\tunknown bundles: ['missing']"),
        (["--unfollow", "missing"], "refused:NOT_FOUND\tunknown bundles: ['missing']"),
        (["--add", "ghost"], "refused:UNKNOWN_SOURCE\tunknown sources: ['ghost']"),
        (["--remove", "ghost"], "refused:UNKNOWN_SOURCE\tunknown sources: ['ghost']"),
    ],
)
def test_a_refusal_is_reported_and_writes_nothing(monkeypatch, capsys, person, args, error):
    if "--user" not in args:
        args = ["--user", str(person), "--follow", "new", *args]
    before = _state(person)

    assert _run(monkeypatch, *args) == 1

    out = capsys.readouterr()
    assert out.out == ""
    assert error in out.err
    assert _state(person) == before
    assert _recomputes(person) == 0


def test_an_email_two_accounts_hold_names_nobody(monkeypatch, capsys, person):
    twin = make_user(email="follower@example.test")

    assert _run(monkeypatch, "--user", "FOLLOWER@example.test", "--follow", "new") == 1

    assert f"ids [{person}, {twin}]" in capsys.readouterr().err
    assert selection.followed(person) == {"old"}
    assert selection.followed(twin) == set()


def test_naming_nothing_to_change_is_a_usage_error(monkeypatch, person):
    with pytest.raises(SystemExit) as usage:
        _run(monkeypatch, "--user", str(person))
    assert usage.value.code == 2


def test_find_skips_an_account_being_deleted(person):
    assert users.find(f" {person} ") == users.find("FOLLOWER@EXAMPLE.TEST") == person
    db.execute("UPDATE users SET deleting_at = now() WHERE id = %s", (person,))
    with pytest.raises(users.UnknownUser):
        users.find(str(person))
