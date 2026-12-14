"""The one owner of source selection.

Four tables say which sources feed whom: `user_sources` (the boards a person
picked one by one), `user_source_groups` (the bundles a person follows),
`managed_board_sources` (the boards a managed board reads) and
`source_groups.members` (the boards a bundle offers). Every insert, update
and delete against them is here: this module is their declared owner, and
`user_sources` is private to it, so `tests/test_table_owners.py` fails on a
write of any of them anywhere else, and on a read of `user_sources` too.

A person's sources are the view `user_source_set`: their picks plus every
active member of every bundle they follow, so a member added to a bundle
later reaches its followers (2026-10-10). Readers read the view.

The Sources page and `python -m api.source_follow` change a person's
selection through the same functions and the same checks here, so a change
is refused, and does, exactly the same from either.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from api import db
from api.problem import refuse


def held(user_id: int) -> list[str]:
    """Every source that reaches the person, sorted."""
    return [
        r["source"]
        for r in db.query(
            "SELECT source FROM user_source_set WHERE user_id = %s ORDER BY source", (user_id,)
        )
    ]


def followed(user_id: int) -> set[str]:
    return {
        r["group_name"]
        for r in db.query(
            "SELECT group_name FROM user_source_groups WHERE user_id = %s", (user_id,)
        )
    }


def _lock(user_id: int) -> None:
    # Two saves from one person read the set, then write it; the person's
    # row serializes them, as it does for saved views.
    db.query_one("SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (user_id,))


def _unfollow(user_id: int, groups_sql: str, params: dict[str, Any]) -> None:
    """Stop following the bundles `groups_sql` names, keeping what each
    reached as picks. Leaving one board of a followed bundle is leaving the
    bundle: the bundle is only theirs while it reaches them whole."""
    db.execute(
        f"""
        WITH dropped AS (
            DELETE FROM user_source_groups
            WHERE user_id = %(uid)s AND group_name IN ({groups_sql})
            RETURNING group_name
        )
        INSERT INTO user_sources (user_id, source)
        SELECT %(uid)s, s.name FROM dropped d
        JOIN source_groups g ON g.name = d.group_name
        CROSS JOIN LATERAL unnest(g.members) AS m(name)
        JOIN sources s ON s.name = m.name AND s.active
        ON CONFLICT DO NOTHING
        """,
        {"uid": user_id, **params},
    )


def change(user_id: int, add: Iterable[str], remove: Iterable[str]) -> tuple[list[str], list[str]]:
    """Subscribe to `add`, unsubscribe from `remove`, in one transaction. A
    name in both ends up subscribed. Returns what the write changed in the
    person's set: a name already held is not "added"."""
    adding = sorted(set(add))
    removing = sorted(set(remove) - set(adding))
    touched = set(adding) | set(removing)
    with db.transaction():
        _lock(user_id)
        before = touched & set(held(user_id))
        _unfollow(
            user_id,
            "SELECT g.name FROM source_groups g CROSS JOIN LATERAL unnest(g.members) AS m(name) "
            "JOIN sources s ON s.name = m.name AND s.active WHERE m.name = ANY(%(remove)s::text[])",
            {"remove": removing},
        )
        db.execute(
            "DELETE FROM user_sources WHERE user_id = %s AND source = ANY(%s)",
            (user_id, removing),
        )
        db.execute(
            "INSERT INTO user_sources (user_id, source) SELECT %s, unnest(%s::text[]) "
            "ON CONFLICT DO NOTHING",
            (user_id, adding),
        )
        after = touched & set(held(user_id))
    return sorted(after - before), sorted(before - after)


def replace(user_id: int, names: Iterable[str]) -> None:
    """The person holds exactly `names`, picked one by one."""
    with db.transaction():
        _lock(user_id)
        db.execute("DELETE FROM user_source_groups WHERE user_id = %s", (user_id,))
        db.execute("DELETE FROM user_sources WHERE user_id = %s", (user_id,))
        db.execute(
            "INSERT INTO user_sources (user_id, source) SELECT %s, unnest(%s::text[])",
            (user_id, sorted(set(names))),
        )


def join_group(user_id: int, group: str, *, only: bool) -> bool:
    """Follow a bundle. `only` first drops every board on offer the person
    holds and every bundle they follow; a held board that is switched off is
    not on offer, so it is kept, the same as a save from the page keeps it.
    Returns whether the person did not follow it before."""
    with db.transaction():
        _lock(user_id)
        joined = group not in followed(user_id)
        if only:
            db.execute("DELETE FROM user_source_groups WHERE user_id = %s", (user_id,))
            db.execute(
                "DELETE FROM user_sources WHERE user_id = %s "
                "AND source IN (SELECT name FROM sources WHERE active)",
                (user_id,),
            )
        db.execute(
            "INSERT INTO user_source_groups (user_id, group_name) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            (user_id, group),
        )
    return joined


def leave_group(user_id: int, group: str) -> bool:
    """Stop following a bundle, keeping what it reached as picks, as dropping
    one of its boards on the page keeps the rest: the person stops receiving
    members added later and loses no board they hold now. (The page's "Off"
    for a bundle is a different write, a drop of every member.) Returns
    whether they followed it."""
    with db.transaction():
        _lock(user_id)
        left = group in followed(user_id)
        _unfollow(user_id, "%(group)s", {"group": group})
    return left


def check_sources(user_id: int, names: Iterable[str], adding: Iterable[str]) -> None:
    """Refuse a name no source has, and refuse a NEW subscription to a board
    that is switched off. A board a person already holds stays theirs after
    it is switched off: on 2026-09-05 eight feeds went inactive under a
    subscriber, and every save of that page was refused whole for naming
    them, so nothing could be saved until the switch was undone."""
    named = set(names)
    rows = db.query("SELECT name, active FROM sources WHERE name = ANY(%s)", (sorted(named),))
    known = {r["name"]: r["active"] for r in rows}
    unknown = sorted(named - set(known))
    if unknown:
        raise refuse(400, "UNKNOWN_SOURCE", f"unknown sources: {unknown}")
    holding = set(held(user_id))
    off = sorted(n for n in set(adding) if not known[n] and n not in holding)
    if off:
        raise refuse(400, "SOURCE_INACTIVE", f"switched off, cannot subscribe: {off}")


def check_groups(follow: Iterable[str], leave: Iterable[str]) -> None:
    """Refuse a bundle that does not exist, and following one that is
    switched off: the page offers only active bundles, so nobody can join a
    switched-off one there. Leaving needs only that the bundle exists, since
    a person keeps following a bundle switched off after they joined it."""
    following, leaving = set(follow), set(leave)
    rows = db.query(
        "SELECT name, active FROM source_groups WHERE name = ANY(%s)",
        (sorted(following | leaving),),
    )
    known = {r["name"]: r["active"] for r in rows}
    unknown = sorted((following | leaving) - set(known))
    if unknown:
        raise refuse(404, "NOT_FOUND", f"unknown bundles: {unknown}")
    off = sorted(n for n in following if not known[n])
    if off:
        raise refuse(404, "NOT_FOUND", f"switched off, cannot follow: {off}")


@dataclass(frozen=True)
class Edit:
    """What an edit changed: the bundles newly followed and left, and the
    sources the person's whole set gained and lost, each sorted."""

    followed: list[str]
    unfollowed: list[str]
    gained: list[str]
    lost: list[str]


def edit(
    user_id: int,
    *,
    follow: Iterable[str] = (),
    unfollow: Iterable[str] = (),
    add: Iterable[str] = (),
    remove: Iterable[str] = (),
    apply: bool,
) -> Edit:
    """Leave `unfollow`, follow `follow`, then pick `add` and drop `remove`
    one by one, in one transaction that runs the page's checks before any
    write, so a refused edit writes nothing. Each step is the page's own: a bundle left keeps
    what it reached as picks, and dropping a board of a followed bundle
    leaves that bundle. A bundle named both to follow and to leave is
    refused; a source named both to add and to remove ends up held, as on
    the page. With `apply` false the edit runs in a transaction that is
    rolled back, and the outcome is what applying would do."""
    following, leaving = set(follow), set(unfollow)
    both = sorted(following & leaving)
    if both:
        raise refuse(400, "CONFLICTING_BUNDLES", f"both followed and unfollowed: {both}")
    adding, removing = set(add), set(remove)
    with db.transaction() if apply else db.rehearsal():
        _lock(user_id)
        check_groups(following, leaving)
        check_sources(user_id, adding | removing, adding)
        held_before, followed_before = set(held(user_id)), followed(user_id)
        for group in sorted(leaving):
            leave_group(user_id, group)
        for group in sorted(following):
            join_group(user_id, group, only=False)
        change(user_id, adding, removing)
        held_after, followed_after = set(held(user_id)), followed(user_id)
    return Edit(
        followed=sorted(followed_after - followed_before),
        unfollowed=sorted(followed_before - followed_after),
        gained=sorted(held_after - held_before),
        lost=sorted(held_before - held_after),
    )


# ---- managed boards ----


def set_board_sources(board_id: int, sources: list[str]) -> None:
    """The board reads exactly `sources`. Runs inside the caller's
    transaction, which holds the board row."""
    db.execute("DELETE FROM managed_board_sources WHERE managed_board_id = %s", (board_id,))
    if sources:
        db.executemany(
            "INSERT INTO managed_board_sources (managed_board_id, source) VALUES (%s, %s)",
            [(board_id, source) for source in sources],
        )


# ---- bundles ----


def save_group(
    name: str, members: list[str] | None, description: str | None, active: bool | None
) -> dict[str, Any]:
    """Create or update a bundle. A field that is None is left as it is."""
    row = db.query_one(
        """
        INSERT INTO source_groups (name, members, description, active)
        VALUES (%(name)s, COALESCE(%(members)s::text[], '{}'), COALESCE(%(description)s, ''),
                COALESCE(%(active)s, TRUE))
        ON CONFLICT (name) DO UPDATE SET
            members = COALESCE(%(members)s::text[], source_groups.members),
            description = COALESCE(%(description)s, source_groups.description),
            active = COALESCE(%(active)s, source_groups.active)
        RETURNING name, members, description, active, created_at
        """,
        {"name": name, "members": members, "description": description, "active": active},
    )
    assert row is not None  # an upsert with RETURNING returns its row
    return row


@dataclass(frozen=True)
class GroupAddition:
    """What add_to_group changed: whether the bundle is new, and the members
    it gained, in the order given."""

    created: bool
    added: list[str]


def add_to_group(name: str, sources: Iterable[str], description: str) -> GroupAddition:
    """Put `sources` in the bundle, creating it with `description` when it
    does not exist. Members it already holds keep their place and the rest
    are appended in the order given; nothing is taken out. Runs inside the
    caller's transaction when there is one."""
    with db.transaction():
        created = (
            db.query_one(
                "INSERT INTO source_groups (name, description) VALUES (%s, %s) "
                "ON CONFLICT (name) DO NOTHING RETURNING name",
                (name, description),
            )
            is not None
        )
        # Held to the commit, so a concurrent save of the bundle cannot
        # write a member list read before these were added.
        group = db.query_one(
            "SELECT members FROM source_groups WHERE name = %s FOR UPDATE", (name,)
        )
        assert group is not None  # inserted above or already there, and locked
        held = set(group["members"])
        added = [source for source in dict.fromkeys(sources) if source not in held]
        if added:
            db.execute(
                "UPDATE source_groups SET members = members || %s::text[] WHERE name = %s",
                (added, name),
            )
    return GroupAddition(created=created, added=added)


def delete_group(name: str) -> bool:
    """Delete a bundle. Its followers keep what it reached, as picks: a
    bundle going away is not the person leaving those boards."""
    with db.transaction():
        for r in db.query(
            "SELECT user_id FROM user_source_groups WHERE group_name = %s ORDER BY user_id",
            (name,),
        ):
            _unfollow(r["user_id"], "%(group)s", {"group": name})
        return (
            db.query_one("DELETE FROM source_groups WHERE name = %s RETURNING name", (name,))
            is not None
        )


# ---- a source leaving the catalog ----


def forget_source(name: str) -> None:
    """Take a source out of every selection before it is deleted. Runs inside
    the caller's transaction."""
    db.execute("DELETE FROM user_sources WHERE source = %s", (name,))
    db.execute(
        "UPDATE source_groups SET members = array_remove(members, %s) WHERE %s = ANY(members)",
        (name, name),
    )
    db.execute("DELETE FROM managed_board_sources WHERE source = %s", (name,))
