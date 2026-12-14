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
  resolver found no board for it (`UNRESOLVED`, with the resolver's reason).

The import is one transaction under one lock, so two at once cannot both add
a board. A preview runs the same steps in a transaction that is rolled back
(`db.rehearsal`), so it reports what applying would do to the catalog as it
stands, by the same code, with nothing kept.

With a bundle named, every created source and every duplicate's keeper is put
in it (created when missing) through `selection.add_to_group`, in the same
transaction: a board nobody's selection reaches is pulled for nobody
(docs/agents/sources-and-boards.md, "A switched-on board must reach
someone").
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, Field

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
    """A report row the resolver found no board for."""

    name: str
    reason: str


def source_name(kind: str, company: str, slug: str | None) -> str:
    """`<format>_<company in snake case>`, as most stored names read
    (`greenhouse_stripe`); the board's own slug when the company has no
    letters or digits. Cut to the longest name a source may have."""
    words = re.sub(r"[^a-z0-9]+", "_", company.lower()).strip("_")
    if not words and slug:
        words = re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_")
    return f"{kind}_{words}"[:80].rstrip("_")


def from_report(board: ResolvedBoard) -> ImportRow | Unresolved:
    """The source a resolver report row asks for. The report's `name` is the
    employer the resolver was given, so it is the company and, in snake case
    after the format, the source name; its `label` is the description. A row
    with no board is kept as Unresolved, so the import reports it."""
    if board.status == "unresolved" or not board.new_url:
        return Unresolved(board.name, board.reason or "the resolver found no board")
    return ImportRow(
        name=source_name(formats.kind(board.new_url), board.name, board.slug),
        listings_url=board.new_url,
        company=board.name,
        description=board.label,
    )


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


@contextmanager
def _unit(apply: bool) -> Iterator[None]:
    with db.transaction() if apply else db.rehearsal():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('source_import', 0))")
        yield


def _add(row: ImportRow, title_pattern: str | None) -> ImportedRow:
    """The row through catalog.add, inside a savepoint, so a refusal undoes
    nothing but the row."""
    try:
        with db.transaction():
            created = catalog.add(
                row.name,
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
        return _refused(row.name, row.listings_url, problem)
    return ImportedRow(
        name=row.name,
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
    rows: Sequence[ImportRow | Unresolved],
    *,
    bundle: str | None,
    title_pattern: str | None,
    apply: bool,
) -> SourceImport:
    """Add every row that passes, switched on, and put each created source
    and each duplicate's keeper in `bundle` when one is named. Rows without
    a title pattern of their own take `title_pattern`. With `apply` false
    nothing is kept, and the outcome is what applying would be."""
    boards = [row for row in rows if isinstance(row, ImportRow)]
    results: list[ImportedRow] = []
    addition: selection.GroupAddition | None = None
    with _unit(apply):
        readers = _readers(boards)
        for row in rows:
            if isinstance(row, Unresolved):
                results.append(
                    _refused(row.name, None, Problem(code=UNRESOLVED, message=row.reason))
                )
                continue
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
            result = _add(row, title_pattern)
            if result.source is not None:
                readers[_board(row.listings_url)] = _Reader(result.source, True)
            results.append(result)
        if bundle is not None:
            addition = selection.add_to_group(
                bundle, [r.source for r in results if r.source is not None], ""
            )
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
            ImportBundle(name=bundle, created=addition.created, added=addition.added)
            if bundle is not None and addition is not None
            else None
        ),
        rows=results,
    )
