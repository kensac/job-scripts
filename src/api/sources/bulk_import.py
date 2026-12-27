"""Many sources added at once: the bulk import an administrator runs over the
board resolver's report (`python -m core.fetching.boards.resolve`).

Every row is added through `catalog.add`, the path a single create takes, so
an imported row is held to exactly the checks a single one is (its company
where the format never names one, its title pattern, its name, one active
reader per board). Each row ends as one of:

- `created`, or `would_create` in a preview: a new source, switched on.
- `duplicate`: a source already reads the row's board (its listings URL,
  without regard to case, as `catalog.check_one_active_per_board` compares
  them), or an earlier row of the import created one. That source, the
  keeper, is named; an existing switched-on reader is preferred over a
  switched-off one. Nothing is written for the row.
- `refused`: `catalog.add` refused it, with that refusal's code, or the
  resolver found no board for it (`UNRESOLVED`, with the resolver's reason),
  or a report row holds a value no source may have (`INVALID_ROW`, such as a
  company name over the limit).

A row read from the resolver's report is named `<format>_<company>`. When
another source already holds that name for a different board (a second
iCIMS tenant of the same employer), or an earlier row of the import took it,
the row is named after its board as well, `<format>_<company>_<board>`, and
is refused DUPLICATE_NAME only when that name is taken too. A row given with
a name of its own keeps that name or is refused.

The import is one transaction under one lock, so two at once cannot both add
a board. A preview runs the same steps in a transaction that is rolled back
(`db.rehearsal`), so it reports what applying would do to the catalog as it
stands, by the same code, with nothing kept.

With a bundle named, every created source and every duplicate's keeper is put
in it (created when missing) through `selection.add_to_group`, in the same
transaction: a board nobody's selection reaches is pulled for nobody
(docs/agents/sources-and-boards.md, "A switched-on board must reach
someone"). The people named as its followers then follow it through
`selection.join_group`, the page's own join, in that transaction too, so a
preview keeps none of it. Following a switched-off bundle is refused, as
the page refuses it (`selection.check_groups`), and the import then keeps
nothing.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, ValidationError

from api import db
from api.problem import Problem, refusal_of
from api.sources import cadence, catalog, selection
from api.sources.catalog import (
    ListingsUrl,
    PullHours,
    SourceCompany,
    SourceDescription,
    SourceName,
)
from core.fetching.boards import formats

UNRESOLVED = "UNRESOLVED"
INVALID_ROW = "INVALID_ROW"


class ImportRow(BaseModel):
    """One source to add, in the fields a single create takes."""

    name: SourceName
    listings_url: Annotated[ListingsUrl, Field(min_length=1)]
    company: SourceCompany | None = None
    description: SourceDescription = ""
    # None takes the import's own title_pattern.
    title_pattern: str | None = None
    ingest_interval_hours: PullHours | None = Field(
        default=None, description=cadence.INTERVAL_DESCRIPTION
    )


class ResolvedBoard(BaseModel):
    """One row of the resolver's JSON report, as `resolve.report_row` writes
    it; the fields the import does not read are ignored."""

    name: str
    label: str = ""
    status: Literal["resolved", "unchanged", "unresolved"]
    new_url: str | None = None
    slug: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Unresolved:
    """A report row that gives no source to add: the resolver found no board
    for it, or, as INVALID_ROW, a value in it is one no source may have."""

    name: str
    reason: str
    code: str = UNRESOLVED


@dataclass(frozen=True)
class NamedRow:
    """A row with the names it may take, in order: a row given with a name
    has that one only; a row the import named from the report has its
    board's alternate after it, taken when another source holds the first."""

    row: ImportRow
    alternate: str | None = None

    @property
    def names(self) -> tuple[str, ...]:
        return (self.row.name,) if self.alternate is None else (self.row.name, self.alternate)


# The longest name a source may have (catalog.SourceName).
_NAME_MAX = 80


def _snake(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def source_name(kind: str, company: str, slug: str | None) -> str:
    """`<format>_<company in snake case>`, as most stored names read
    (`greenhouse_stripe`); the board's own slug when the company has no
    letters or digits. Cut to the longest name a source may have."""
    words = _snake(company) or _snake(slug or "")
    return f"{kind}_{words}"[:_NAME_MAX].rstrip("_")


def _board_tag(listings_url: str, slug: str | None) -> str:
    """The board within its format, in snake case: the tenant the resolver
    reported, else the one the format's own `board_of` reads off the
    listings URL, else the URL's host (a format on employers' own domains)."""
    if not slug:
        board_of = formats.format_for_url(listings_url).board_of
        slug = next((b.slug for b in board_of(listings_url)), None) if board_of else None
    return _snake(slug or urlparse(listings_url).netloc)


def _alternate_name(name: str, tag: str) -> str:
    """`name` with the board's tag after it, the name cut so the tag fits."""
    tag = tag[: _NAME_MAX - 2]
    return f"{name[: _NAME_MAX - len(tag) - 1].rstrip('_')}_{tag}"


def from_report(board: ResolvedBoard) -> NamedRow | Unresolved:
    """The source a resolver report row asks for. The report's `name` is the
    employer the resolver was given, so it is the company and, in snake case
    after the format, the source name; its `label` is the description. A row
    with no board, or with a value over a source's limits, is kept as
    Unresolved, so the import reports it and adds the others."""
    if board.status == "unresolved" or not board.new_url:
        return Unresolved(board.name, board.reason or "the resolver found no board")
    name = source_name(formats.kind(board.new_url), board.name, board.slug)
    tag = _board_tag(board.new_url, board.slug)
    try:
        row = ImportRow(
            name=name,
            listings_url=board.new_url,
            company=board.name,
            description=board.label,
        )
    except ValidationError as exc:
        reason = "; ".join(f"{error['loc'][0]}: {error['msg']}" for error in exc.errors())
        return Unresolved(board.name, reason, INVALID_ROW)
    return NamedRow(row, _alternate_name(name, tag) if tag else None)


class ImportedRow(BaseModel):
    """What the import did, or would do, with one row, in the order given."""

    name: str
    listings_url: str | None
    outcome: Literal["created", "would_create", "duplicate", "refused"]
    # The created source, or the duplicate's keeper.
    source: str | None = None
    # Whether that source is switched on: a switched-off keeper reaches no
    # bundle follower until it is switched back on.
    source_active: bool | None = None
    code: str | None = None
    message: str | None = None


class ImportCounts(BaseModel):
    create: int
    duplicate: int
    # Refused rows by refusal code.
    refused: dict[str, int]


class ImportBundle(BaseModel):
    name: str
    created: bool
    # Sources the bundle did not hold before the import.
    added: list[str]
    # The people, by id, who did not follow the bundle before the import and
    # do after it.
    followed_by: list[int]


class SourceImport(BaseModel):
    """The whole outcome. Every row is in `rows`: it answers one request,
    whose own size bounds it, and nothing stored stands behind it to page
    through."""

    applied: bool
    counts: ImportCounts
    bundle: ImportBundle | None
    rows: list[ImportedRow]


@dataclass(frozen=True)
class _Reader:
    name: str
    active: bool


def _board(listings_url: str) -> str:
    """A board's identity, as check_one_active_per_board compares URLs."""
    return listings_url.lower()


def _readers(rows: Sequence[ImportRow]) -> dict[str, _Reader]:
    """The source already reading each row's board: a switched-on one first,
    then the oldest."""
    return {
        r["board"]: _Reader(r["name"], r["active"])
        for r in db.query(
            "SELECT DISTINCT ON (lower(listings_url)) lower(listings_url) AS board, name, active "
            "FROM sources WHERE lower(listings_url) = ANY(%s) "
            "ORDER BY lower(listings_url), active DESC, created_at, name",
            ([_board(row.listings_url) for row in rows],),
        )
    }


def _add(row: ImportRow, names: Sequence[str], title_pattern: str | None) -> ImportedRow:
    """The row through catalog.add under the first of `names` no source
    holds: only DUPLICATE_NAME moves on to the next name, and the last
    name's refusal is the row's."""
    result = _create(row, names[0], title_pattern)
    for name in names[1:]:
        if result.code != "DUPLICATE_NAME":
            break
        result = _create(row, name, title_pattern)
    return result


def _create(row: ImportRow, name: str, title_pattern: str | None) -> ImportedRow:
    """The row through catalog.add as `name`, inside a savepoint, so a
    refusal undoes nothing but this try."""
    try:
        with db.transaction():
            created = catalog.add(
                name,
                row.listings_url,
                description=row.description,
                company=row.company,
                title_pattern=row.title_pattern if row.title_pattern is not None else title_pattern,
                cap_hours=row.ingest_interval_hours,
            )
    except Exception as exc:
        problem = refusal_of(exc)
        if problem is None:
            raise
        return _refused(name, row.listings_url, problem)
    return ImportedRow(
        name=name,
        listings_url=row.listings_url,
        outcome="created",
        source=created.name,
        source_active=created.active,
    )


def _refused(name: str, listings_url: str | None, problem: Problem) -> ImportedRow:
    return ImportedRow(
        name=name,
        listings_url=listings_url,
        outcome="refused",
        code=problem.code,
        message=problem.message,
    )


def import_sources(
    rows: Sequence[ImportRow | NamedRow | Unresolved],
    *,
    bundle: str | None,
    title_pattern: str | None,
    apply: bool,
    followers: Sequence[int] = (),
) -> SourceImport:
    """Add every row that passes, switched on, and put each created source
    and each duplicate's keeper in `bundle` when one is named, which each of
    `followers` then follows. Rows without a title pattern of their own take
    `title_pattern`. With `apply` false nothing is kept, and the outcome is
    what applying would be."""
    if followers and bundle is None:
        raise ValueError("followers follow the import's bundle, and none is named")
    named = [row if isinstance(row, Unresolved | NamedRow) else NamedRow(row) for row in rows]
    boards = [row.row for row in named if isinstance(row, NamedRow)]
    results: list[ImportedRow] = []
    addition: selection.GroupAddition | None = None
    followed_by: list[int] = []
    with catalog.batch(apply):
        readers = _readers(boards)
        for entry in named:
            if isinstance(entry, Unresolved):
                results.append(
                    _refused(entry.name, None, Problem(code=entry.code, message=entry.reason))
                )
                continue
            row = entry.row
            reader = readers.get(_board(row.listings_url))
            if reader is not None:
                results.append(
                    ImportedRow(
                        name=row.name,
                        listings_url=row.listings_url,
                        outcome="duplicate",
                        source=reader.name,
                        source_active=reader.active,
                    )
                )
                continue
            result = _add(row, entry.names, title_pattern)
            if result.source is not None:
                readers[_board(row.listings_url)] = _Reader(result.source, True)
            results.append(result)
        if bundle is not None:
            addition = selection.add_to_group(
                bundle, [r.source for r in results if r.source is not None], ""
            )
            if followers:
                selection.check_groups([bundle], [])
                followed_by = [
                    user_id
                    for user_id in dict.fromkeys(followers)
                    if selection.join_group(user_id, bundle, only=False)
                ]
    if not apply:
        results = [
            r.model_copy(update={"outcome": "would_create"}) if r.outcome == "created" else r
            for r in results
        ]
    return SourceImport(
        applied=apply,
        counts=ImportCounts(
            create=sum(r.outcome in ("created", "would_create") for r in results),
            duplicate=sum(r.outcome == "duplicate" for r in results),
            refused=dict(Counter(r.code for r in results if r.code is not None)),
        ),
        bundle=(
            ImportBundle(
                name=bundle,
                created=addition.created,
                added=addition.added,
                followed_by=followed_by,
            )
            if bundle is not None and addition is not None
            else None
        ),
        rows=results,
    )
