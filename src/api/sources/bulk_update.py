"""Many existing sources changed at once: repointing a switched-off source at
a board's new listings URL (and its company) and switching it back on, or
switching sources on and off, from a list an administrator prepared.

Every row is written through `catalog.edit`, the path a single edit (PATCH
/admin/sources/{name}) takes, so a row is held to exactly the checks a single
edit is (the format read off its URL and the company that format needs, its
title pattern, one active reader per board). Each row ends as one of:

- `updated`, or `would_update` in a preview: the edit moved at least one
  stored value, named in `changed`.
- `unchanged`: the edit passed its checks and would leave the source as it
  is, so nothing is written for it.
- `refused`: `catalog.edit` refused it, with that refusal's code.
- `not_found`: no source has the row's name.

The rows are applied in the order given, in one transaction under the lock
every catalog batch takes (`catalog.batch`), so a row is checked against the
catalog as the rows before it left it: two rows switching on two readers of
one board pass the first and refuse the second. A preview runs the same steps
in a transaction that is rolled back, so it reports what applying would do,
by the same code, with nothing kept.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api import db
from api.problem import refusal_of
from api.sources import catalog
from api.sources.catalog import CatalogSource, ListingsUrl, SourceCompany, SourceName
from api.updates import NonNullUpdate


class UpdateRow(BaseModel):
    """One source to change, in the fields a single edit takes. An omitted
    field is left as stored; a null or empty company or title pattern clears
    it, as in a single edit."""

    # A misspelt field would otherwise be dropped and the row read as a
    # change to fewer fields than its author meant.
    model_config = ConfigDict(extra="forbid")

    name: SourceName
    listings_url: NonNullUpdate[ListingsUrl] = None
    company: SourceCompany | None = None
    active: NonNullUpdate[bool] = None
    # Bounded by catalog.edit, which lets a stored pattern through unchanged.
    title_pattern: str | None = None

    def changes(self) -> dict[str, object]:
        """The columns this row sets, as `catalog.edit` takes them."""
        return self.model_dump(exclude_unset=True, exclude={"name"})


class UpdatedRow(BaseModel):
    """What the update did, or would do, with one row, in the order given."""

    name: str
    outcome: Literal["updated", "would_update", "unchanged", "refused", "not_found"]
    # The stored values the row moved, by column.
    changed: list[str] = []
    code: str | None = None
    message: str | None = None


class UpdateCounts(BaseModel):
    update: int
    unchanged: int
    not_found: int
    # Refused rows by refusal code.
    refused: dict[str, int]


class SourceUpdate(BaseModel):
    """The whole outcome. Every row is in `rows`: the list given bounds it,
    and nothing stored stands behind it to page through."""

    applied: bool
    counts: UpdateCounts
    rows: list[UpdatedRow]


class _Unchanged(Exception):
    """Rolls back an edit that moved nothing, so an unchanged row writes
    nothing."""


def _changed(columns: Iterable[str], before: CatalogSource, after: CatalogSource) -> list[str]:
    """The columns of those the row set whose stored value moved."""
    return [column for column in columns if getattr(after, column) != getattr(before, column)]


def _update(row: UpdateRow) -> UpdatedRow:
    """The row through catalog.edit, inside a savepoint, so a refusal or an
    edit that moves nothing undoes nothing but the row."""
    before = catalog.get(row.name)
    if before is None:
        return UpdatedRow(name=row.name, outcome="not_found")
    try:
        with db.transaction():
            changes = row.changes()
            changed = _changed(changes, before, catalog.edit(row.name, changes))
            if not changed:
                raise _Unchanged
    except _Unchanged:
        return UpdatedRow(name=row.name, outcome="unchanged")
    except Exception as exc:
        problem = refusal_of(exc)
        if problem is None:
            raise
        return UpdatedRow(
            name=row.name, outcome="refused", code=problem.code, message=problem.message
        )
    return UpdatedRow(name=row.name, outcome="updated", changed=changed)


def update_sources(rows: Sequence[UpdateRow], *, apply: bool) -> SourceUpdate:
    """Apply every row that passes, in order. With `apply` false nothing is
    kept, and the outcome is what applying would be."""
    with catalog.batch(apply):
        results = [_update(row) for row in rows]
    if not apply:
        results = [
            r.model_copy(update={"outcome": "would_update"}) if r.outcome == "updated" else r
            for r in results
        ]
    return SourceUpdate(
        applied=apply,
        counts=UpdateCounts(
            update=sum(r.outcome in ("updated", "would_update") for r in results),
            unchanged=sum(r.outcome == "unchanged" for r in results),
            not_found=sum(r.outcome == "not_found" for r in results),
            refused=dict(Counter(r.code for r in results if r.code is not None)),
        ),
        rows=results,
    )
