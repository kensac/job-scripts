"""Admin bulk import of sources: many rows, previewed, then applied.

The rules and the write are api.sources.bulk_import's, which adds each row
through the same owner function as a single create.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import require_admin
from api.sources import bulk_import
from api.sources.bulk_import import ImportRow, ResolvedBoard, SourceImport

router = APIRouter()


class SourceImportBody(BaseModel):
    """Rows as a single create takes them (`rows`), or the resolver's JSON
    report as it was written (`report`); one of the two."""

    rows: list[ImportRow] = Field(default_factory=list)
    report: list[ResolvedBoard] = Field(
        default_factory=list,
        description="Rows of `python -m core.fetching.boards.resolve --out`. A row's name is the "
        "company and, after its format in snake case, the source name "
        "(`greenhouse_acme_robotics`), with the board's tenant after it when another board's "
        "source holds that name (`icims_daifuku_careers_jbw`); its label is the description; "
        "an unresolved row is refused as UNRESOLVED.",
    )
    bundle: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = Field(
        default=None,
        description="Created sources and every duplicate's keeper join this bundle, created "
        "when missing.",
    )
    title_pattern: str | None = Field(
        default=None, description="The title pattern of every row that names none of its own."
    )
    dry_run: bool = Field(
        description="True previews: the same steps in a transaction that is rolled back."
    )


@router.post("/sources/import")
def import_sources(
    body: SourceImportBody, user: AuthedUser = Depends(require_admin)
) -> SourceImport:
    """Add many sources at once. Each row is created through the single
    create's checks, is a duplicate of the source already reading its board,
    or is refused with that check's code; the outcome lists every row."""
    if bool(body.rows) == bool(body.report):
        raise refuse(400, "ONE_INPUT", "give rows or a resolver report, not both or neither")
    rows = body.rows or [bulk_import.from_report(board) for board in body.report]
    return bulk_import.import_sources(
        rows, bundle=body.bundle, title_pattern=body.title_pattern, apply=not body.dry_run
    )
