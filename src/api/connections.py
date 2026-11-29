"""Lists are connections: a client asks for the `first` nodes `after` a
cursor and is given the nodes, `page_info` (the cursor of the last node and
whether more follow) and `total_count`. No page numbers and no offsets: a
cursor names a position in the order, so rows added or recomputed between
two requests neither repeat nor go missing (docs/agents/visibility.md).

A cursor is opaque to the client: url-safe base64 of a JSON object that
names the query it was read under and the last node's position in it, the
encoding the public job lists already used. A cursor from another query is
refused rather than read in the wrong order."""

from __future__ import annotations

import base64
import binascii
import datetime
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from api.problem import refuse

# The most nodes one request may ask for. A guard on the response, not the
# page a client shows: the largest nodes (a source's analytics, about 2.9 KB)
# make 500 about 1.5 MB, where all 9,571 of them made 25 MB.
MAX_FIRST = 500


class PageInfo(BaseModel):
    end_cursor: str | None
    has_next_page: bool


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode_cursor(cursor: str, query: dict[str, Any]) -> Any:
    """The position a cursor names, if it was read under `query`."""
    try:
        parsed = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if not isinstance(parsed, dict) or set(parsed) != {"query", "position"}:
            raise ValueError
        if parsed["query"] != query:
            raise ValueError
        return parsed["position"]
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError) as exc:
        raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query") from exc


def cursor_for(query: dict[str, Any], position: Any) -> str:
    return encode_cursor({"query": query, "position": position})


def _json_value(value: Any) -> Any:
    """A sort value as a cursor can carry it. A timestamp travels as its ISO
    text and is cast back by the column's type in `Keyset.after`."""
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


@dataclass(frozen=True)
class Keyset:
    """The order a SQL list is read in as a connection: one sort expression,
    then a unique tie-break that runs the same way, NULLs last whichever way
    the sort runs (as api.sorting orders every list).

    `sort_type` and `tie_type` are the Postgres types the cursor's values are
    cast back to. `nullable=False` says the sort expression cannot be NULL,
    which lets the position be one row comparison the planner can walk an
    index with, where the NULL-aware form is a disjunction it cannot. A sort
    that is its own tie-break (an id) is one column, compared alone, so the
    primary key serves it."""

    sort: str
    sort_type: str
    tie: str
    tie_type: str
    descending: bool
    nullable: bool = True

    def order_by(self) -> str:
        way = "DESC" if self.descending else "ASC"
        if self.sort == self.tie:
            return f"{self.tie} {way}"
        nulls = " NULLS LAST" if self.nullable else ""
        return f"{self.sort} {way}{nulls}, {self.tie} {way}"

    def after(self, position: list[Any] | None, params: dict[str, Any]) -> str:
        """A predicate for the rows after `position`, a [sort, tie] pair from
        `position_of`; TRUE with no position. Adds its values to `params`."""
        if position is None:
            return "TRUE"
        if not isinstance(position, list) or len(position) != 2 or position[1] is None:
            raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
        value, tie = position
        params["after_sort"] = value
        params["after_tie"] = tie
        past = "<" if self.descending else ">"
        sort = f"%(after_sort)s::{self.sort_type}"
        after_tie = f"%(after_tie)s::{self.tie_type}"
        if self.sort == self.tie:
            return f"{self.tie} {past} {after_tie}"
        if not self.nullable:
            return f"({self.sort}, {self.tie}) {past} ({sort}, {after_tie})"
        if value is None:
            return f"({self.sort} IS NULL AND {self.tie} {past} {after_tie})"
        return (
            f"({self.sort} {past} {sort} OR ({self.sort} = {sort} AND {self.tie} {past} "
            f"{after_tie}) OR {self.sort} IS NULL)"
        )


def position_of(sort_value: Any, tie_value: Any) -> list[Any]:
    """A node's position under a Keyset, as a cursor carries it."""
    return [_json_value(sort_value), _json_value(tie_value)]


def page_of(
    rows: list[Any], first: int, query: dict[str, Any], position: Callable[[Any], list[Any]]
) -> tuple[list[Any], PageInfo]:
    """The first `first` of `rows`, read with one extra to learn whether more
    follow, and the page_info that continues after the last of them."""
    nodes = rows[:first]
    return nodes, PageInfo(
        end_cursor=cursor_for(query, position(nodes[-1])) if nodes else None,
        has_next_page=len(rows) > first,
    )


@dataclass(frozen=True)
class SortKey:
    """One column of a sort stack: its expression, the Postgres type a
    cursor's value is cast back to, its direction, and whether it can be
    NULL (NULLs sort last whichever way the column runs)."""

    expression: str
    type: str
    descending: bool
    nullable: bool = True


@dataclass(frozen=True)
class SortStack:
    """The order a SQL list is read in when it keeps api.sorting's sort
    stack: several keys, each in its own direction, the last of them unique
    and never NULL. Keyset is the one-key form, whose position a planner can
    walk an index with; this one is a predicate over a list's computed rows,
    for an order no index carries (an aggregate's columns).

    A node's position is its value under each key, in order."""

    keys: tuple[SortKey, ...]

    def order_by(self) -> str:
        return ", ".join(
            f"{k.expression} {'DESC' if k.descending else 'ASC'}"
            + (" NULLS LAST" if k.nullable else "")
            for k in self.keys
        )

    def after(self, position: list[Any] | None, params: dict[str, Any]) -> str:
        """A predicate for the rows after `position`; TRUE with no position.
        A row is after when it ties every earlier key and is past the
        position on one, and a NULL is past every value but itself."""
        if position is None:
            return "TRUE"
        if (
            not isinstance(position, list)
            or len(position) != len(self.keys)
            or position[-1] is None
        ):
            raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
        branches = []
        ties: list[str] = []
        for i, (key, value) in enumerate(zip(self.keys, position, strict=True)):
            name = f"after_{i}"
            params[name] = value
            at = f"%({name})s::{key.type}"
            if value is not None:
                past = f"{key.expression} {'<' if key.descending else '>'} {at}"
                if key.nullable:
                    past = f"({past} OR {key.expression} IS NULL)"
                branches.append(" AND ".join([*ties, past]))
            ties.append(f"{key.expression} IS NOT DISTINCT FROM {at}")
        return "(" + " OR ".join(f"({b})" for b in branches) + ")" if branches else "FALSE"

    def position(self, values: list[Any]) -> list[Any]:
        """A node's position, as a cursor carries it."""
        return [_json_value(v) for v in values]
