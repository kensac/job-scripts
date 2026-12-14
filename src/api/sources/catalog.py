"""The source catalog: the one writer of `sources` rows.

A source is a board the fleet pulls: its listings URL, the company it
belongs to, the title pattern that admits its postings, whether it is
switched on, and its cap on the computed pull interval (api.sources.cadence).
An administrator adds, edits, removes and switches sources in bulk here, and
ingest switches off a board whose pulls keep failing. The interval each pull
stores is cadence.record_pull's; who reads a source is selection's.

The rules a row can get wrong silently are checked on every write: a board
on a system that never names its company needs one, a title pattern must
compile and stay within TITLE_PATTERN_MAX, and no board is read by two active
sources.
"""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, Field

from api import db, telemetry
from api.config_keys.fetching import INGEST_GIVE_UP_AFTER_FAILURES
from api.problem import refuse
from api.sources import cadence, selection
from core.fetching.boards import formats

logger = logging.getLogger(__name__)


# What a request may write into one source row's fields, declared once for
# every request that writes one: a single create or edit, and a bulk import.
SourceName = Annotated[str, Field(min_length=1, max_length=80)]
ListingsUrl = Annotated[str, Field(max_length=1000)]
SourceDescription = Annotated[str, Field(max_length=500)]
SourceCompany = Annotated[str, Field(max_length=200)]
# Bounded above by a week, so a typo cannot park a board for a year while it
# reads as active.
PullHours = Annotated[int, Field(ge=1, le=168)]


class CatalogSource(BaseModel):
    """A source row as stored, plus the format read off its URL. `kind` is
    never a column: it is derived from `listings_url` every time, so it cannot
    drift from what ingest will do with the row."""

    name: str
    listings_url: str
    description: str
    active: bool
    created_at: datetime.datetime
    company: str | None
    title_pattern: str | None
    ingest_interval_hours: int = Field(description=cadence.INTERVAL_DESCRIPTION)
    pull_cap_hours: int | None = Field(default=None, description=cadence.CAP_DESCRIPTION)
    kind: str


class Attached(BaseModel):
    """What still hangs off a source, and therefore what deleting it would
    orphan."""

    jobs: int
    subscribers: int
    board_rows: int
    managed_boards: int


@dataclass(frozen=True)
class CapChange:
    """A new "pull at least every N hours" cap for a source; None clears it."""

    hours: int | None


@dataclass(frozen=True)
class Switched:
    """The sources a bulk switch selected, and those whose row it changed."""

    selected: list[str]
    changed: list[str]


_SOURCE_COLS = (
    "name, listings_url, description, active, created_at, company, title_pattern, pull_cap_hours"
)

# The write of a source's cap, from a `cap` parameter: the cap itself, and
# the interval an image from before the computed one reads (api.sources.cadence).
_CAP_ASSIGNMENT = (
    "pull_cap_hours = %(cap)s, "
    f"ingest_interval_hours = COALESCE(%(cap)s, {cadence.LEGACY_INTERVAL_HOURS})"
)

# The limit since #315. It binds what an admin writes, not what is stored:
# 2,483 sources held one 583-character pattern on 2026-10-10, and an edit that
# leaves a stored pattern as it is must not be refused for its length.
TITLE_PATTERN_MAX = 500


def check_pattern_length(title_pattern: str | None, stored: str | None) -> None:
    if title_pattern and title_pattern != stored and len(title_pattern) > TITLE_PATTERN_MAX:
        raise refuse(
            400,
            "TITLE_PATTERN_TOO_LONG",
            f"title_pattern: at most {TITLE_PATTERN_MAX} characters",
        )


def _check_source(
    listings_url: str, company: str | None, title_pattern: str | None, stored: str | None = None
) -> None:
    """The facts a source row can get wrong silently: a company board on a
    system that never names the company, and a pattern that ingest cannot
    compile. Both would surface only as a failed ingest an hour later.
    `stored` is the pattern the row holds now, which is valid as it is."""
    check_pattern_length(title_pattern, stored)
    board_format = formats.format_for_url(listings_url)
    if board_format.needs_company and not (company or "").strip():
        raise refuse(
            400,
            "COMPANY_REQUIRED",
            f"a {board_format.name} board never names its company; "
            "set company to the employer it belongs to",
        )
    if title_pattern:
        try:
            re.compile(title_pattern, re.IGNORECASE)
        except re.error as exc:
            raise refuse(400, "BAD_TITLE_PATTERN", f"title_pattern: {exc}") from exc


def check_one_active_per_board(turning_on: dict[str, str]) -> None:
    """Refuses to make these sources (name to listings URL) active when another
    active source, or another of them, reads the same board. Workday and Ashby
    read the path without regard to case, so a case-only difference is the same
    board, and its postings get different URLs: each is verified, filtered and
    shown twice. On 2026-10-18, 91 boards were read by two or more sources."""
    clash = db.query_one(
        "SELECT c.name, s.name AS other FROM unnest(%(names)s::text[], %(urls)s::text[]) "
        "c(name, url) JOIN sources s ON lower(s.listings_url) = lower(c.url) "
        "AND s.name <> c.name AND (s.active OR s.name = ANY(%(names)s)) "
        "ORDER BY c.name, s.name LIMIT 1",
        {"names": list(turning_on), "urls": list(turning_on.values())},
    )
    if clash:
        raise refuse(
            409,
            "DUPLICATE_BOARD",
            f"{clash['name']} reads the same board as active source {clash['other']}; "
            "switch one off",
            source=clash["name"],
            other=clash["other"],
        )


@contextmanager
def batch(apply: bool) -> Iterator[None]:
    """One transaction for many writes through this module, under the lock
    every batch takes, so two batches never interleave their checks of which
    source reads a board. With `apply` false it is a rehearsal: the same
    statements see each other's writes, and the transaction is rolled back,
    so a preview reports what applying would do and keeps nothing."""
    with db.transaction() if apply else db.rehearsal():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('source_catalog_batch', 0))")
        yield


def _catalog_source(row: dict[str, Any]) -> CatalogSource:
    [served] = cadence.served([row])
    return CatalogSource(**served, kind=formats.kind(row["listings_url"]))


def get(name: str) -> CatalogSource | None:
    """One source as stored, title_pattern included."""
    row = db.query_one(f"SELECT {_SOURCE_COLS} FROM sources WHERE name = %s", (name,))
    return _catalog_source(row) if row else None


def add(
    name: str,
    listings_url: str,
    *,
    description: str = "",
    active: bool = True,
    company: str | None = None,
    title_pattern: str | None = None,
    cap_hours: int | None = None,
) -> CatalogSource:
    """The one way a new source row is written: validated, and refused when
    the name exists or, switched on, when an active source reads the same
    board."""
    _check_source(listings_url, company, title_pattern)
    if db.query_one("SELECT name FROM sources WHERE name = %s", (name,)):
        raise refuse(409, "DUPLICATE_NAME", "source name exists")
    if active:
        check_one_active_per_board({name: listings_url})
    row = db.query_one(
        "INSERT INTO sources (name, listings_url, description, active, company, title_pattern, "
        "pull_cap_hours, ingest_interval_hours) VALUES (%(name)s, %(url)s, %(description)s, "
        "%(active)s, %(company)s, %(pattern)s, %(cap)s, "
        f"COALESCE(%(cap)s, {cadence.LEGACY_INTERVAL_HOURS})) RETURNING {_SOURCE_COLS}",
        {
            "name": name,
            "url": listings_url,
            "description": description,
            "active": active,
            "company": (company or "").strip() or None,
            "pattern": (title_pattern or "").strip() or None,
            "cap": cap_hours,
        },
    )
    assert row is not None  # an insert with RETURNING always yields its row
    return _catalog_source(row)


def edit(name: str, changes: dict[str, Any], cap: CapChange | None = None) -> CatalogSource:
    """Write `changes` (column to value) and `cap` to the source, validated
    against the row they leave. An empty company or pattern clears it."""
    if not changes and cap is None:
        raise refuse(400, "EMPTY_PATCH", "no fields to update")
    changes = dict(changes)
    for column in ("company", "title_pattern"):
        if column in changes:
            changes[column] = (changes[column] or "").strip() or None
    current = db.query_one(f"SELECT {_SOURCE_COLS} FROM sources WHERE name = %s", (name,))
    if not current:
        raise refuse(404, "NOT_FOUND", "unknown source")
    merged = {**current, **changes}
    _check_source(
        merged["listings_url"], merged["company"], merged["title_pattern"], current["title_pattern"]
    )
    if merged["active"] and ("active" in changes or "listings_url" in changes):
        check_one_active_per_board({name: merged["listings_url"]})
    assignments = [f"{column} = %({column})s" for column in changes]
    if cap is not None:
        assignments.append(_CAP_ASSIGNMENT)
    row = db.query_one(
        f"UPDATE sources SET {', '.join(assignments)} WHERE name = %(name)s "
        f"RETURNING {_SOURCE_COLS}",
        {"name": name, **changes, "cap": cap.hours if cap else None},
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown source")
    return _catalog_source(row)


def attached(name: str) -> Attached:
    """What hangs off the source now. Refuses a source that does not exist."""
    if not db.query_one("SELECT name FROM sources WHERE name = %s", (name,)):
        raise refuse(404, "NOT_FOUND", "unknown source")
    row = db.query_one(
        """
        SELECT (SELECT count(*) FROM jobs WHERE source = %(n)s) AS jobs,
               (SELECT count(*) FROM user_source_set WHERE source = %(n)s) AS subscribers,
               (SELECT count(*) FROM user_jobs uj JOIN jobs j ON j.id = uj.job_id
                WHERE j.source = %(n)s) AS board_rows,
               (SELECT count(*) FROM managed_board_sources
                WHERE source = %(n)s) AS managed_boards
        """,
        {"n": name},
    )
    # The aggregate always returns exactly one row, but assert it rather than
    # subscript an Optional - a silent None here would 500 mid-delete.
    assert row is not None
    return Attached(**row)


def remove(name: str) -> None:
    """Delete the source, taking it out of every selection first. Group
    memberships are always cleaned up, because a group pointing at a deleted
    source is silent debris. Runs inside the caller's transaction when there
    is one, which is how a managed board reading the source moves its
    revision in the same commit."""
    with db.transaction():
        selection.forget_source(name)
        db.execute("DELETE FROM sources WHERE name = %s", (name,))


def _selected(names: Iterable[str], kind: str | None, group: str | None) -> set[str]:
    """The union of the named sources, the group's members, and every source
    whose listings URL is of the given kind."""
    chosen: set[str] = set(names)
    if group is not None:
        source_group = db.query_one("SELECT members FROM source_groups WHERE name = %s", (group,))
        if not source_group:
            raise refuse(404, "NOT_FOUND", "unknown group")
        chosen |= set(source_group["members"])
    if kind is not None:
        chosen |= {
            source_row["name"]
            for source_row in db.query("SELECT name, listings_url FROM sources")
            if formats.kind(source_row["listings_url"]) == kind
        }
    return chosen


def _copies_left_off(chosen: set[str]) -> list[str]:
    """The selected sources a switch on must leave off.

    Switching on never makes a second active reader of one board (see
    check_one_active_per_board): a selected copy of a board that an active
    source, or an earlier-created selected one, already reads stays off. A
    bundle holds a switched-off copy beside its keeper.
    """
    return [
        row["name"]
        for row in db.query(
            "SELECT s.name FROM sources s WHERE s.name = ANY(%(names)s) AND NOT s.active "
            "AND EXISTS (SELECT 1 FROM sources o WHERE o.name <> s.name "
            "AND lower(o.listings_url) = lower(s.listings_url) AND (o.active "
            "OR (o.name = ANY(%(names)s) AND (o.created_at, o.name) < (s.created_at, s.name))))",
            {"names": sorted(chosen)},
        )
    ]


def switch(
    *,
    names: Iterable[str] = (),
    kind: str | None = None,
    group: str | None = None,
    active: bool | None = None,
    cap_hours: int | None = None,
) -> Switched:
    """Set a whole category of boards on or off, or cap how long each goes
    unpulled, or both.

    sources.active is already the switch that stops both the scrape and the AI
    spend on a board's postings (core.reach.SUBSCRIBED_SOURCE), and the
    cap bounds the interval the scheduler computes (api.sources.cadence), so a
    category is a way of SELECTING rows for those writes, not a second layer
    of state. The selection is the union of `names`, the bundle `group`, and
    every board of format `kind` (formats.kind). A switch on leaves off a copy
    of a board another active source reads. A cap is cleared one source at a
    time, by `edit`.
    """
    names = list(names)
    if kind is None and group is None and not names:
        raise refuse(400, "NO_SELECTION", "give a kind, a group, or names")
    if active is None and cap_hours is None:
        raise refuse(400, "NOTHING_TO_SET", "give active, ingest_interval_hours, or both")
    chosen = _selected(names, kind, group)
    copies = _copies_left_off(chosen) if active else []
    fields_to_set = {
        column: value
        for column, value in (("active", active), ("pull_cap_hours", cap_hours))
        if value is not None
    }
    target = {column: f"%({column})s" for column in fields_to_set}
    if copies:
        target["active"] = "CASE WHEN name = ANY(%(copies)s) THEN active ELSE %(active)s END"
    # A row changes when one of the asked-for values moves; the column an
    # image from before the computed interval reads follows the cap.
    written = dict(target)
    if cap_hours is not None:
        written["ingest_interval_hours"] = "%(pull_cap_hours)s"
    changed = db.query(
        "UPDATE sources SET "
        + ", ".join(f"{column} = {value}" for column, value in written.items())
        + " WHERE name = ANY(%(names)s) AND ("
        + " OR ".join(f"{column} IS DISTINCT FROM {value}" for column, value in target.items())
        + ") RETURNING name",
        {**fields_to_set, "names": sorted(chosen), "copies": copies},
    )
    return Switched(selected=sorted(chosen), changed=sorted(r["name"] for r in changed))


def switch_off_after_failures(name: str, failures: int, error: BaseException) -> bool:
    """`failures` pulls of the board in a row have failed, the one ending now
    included. At ingest_give_up_after_failures the board is switched off,
    which makes its postings unavailable (catalog.AVAILABLE) and puts it on
    the sources_switched_off warning so an administrator sees why. Switched
    back on, the board is pulled at the next cycle and one more failure
    switches it off again. Returns whether this call switched it off."""
    if failures < INGEST_GIVE_UP_AFTER_FAILURES.read():
        return False
    if not db.execute_count(
        "UPDATE sources SET active = false WHERE name = %s AND active", (name,)
    ):
        return False
    logger.warning(f"Ingest {name}: switched off after {failures} failed pulls in a row")
    telemetry.capture(
        "source_switched_off",
        properties={"source": name, "failures": failures, "error": str(error)[:500]},
    )
    return True
