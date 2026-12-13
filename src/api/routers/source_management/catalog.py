"""Admin source catalog routes: create, read, edit and delete one source.

The writes and the checks on a row are api.sources.catalog's.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db, managed_boards
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import require_admin
from api.sources import cadence, catalog
from api.sources.catalog import Attached, CapChange, CatalogSource
from api.updates import NonNullUpdate

router = APIRouter()


class SourceDeleted(BaseModel):
    ok: bool
    deleted: str
    was_attached: Attached


class SourceBody(BaseModel):
    name: NonNullUpdate[Annotated[str, Field(min_length=1, max_length=80)]] = None
    listings_url: NonNullUpdate[Annotated[str, Field(max_length=1000)]] = None
    description: NonNullUpdate[Annotated[str, Field(max_length=500)]] = None
    active: NonNullUpdate[bool] = None
    company: str | None = Field(default=None, max_length=200)
    # Bounded by api.sources.catalog, which lets a stored pattern through unchanged.
    title_pattern: str | None = None
    # Either sets the cap; only pull_cap_hours clears it, with null. Bounded
    # above by a week so a typo cannot park a board for a year while it
    # reads as active.
    ingest_interval_hours: NonNullUpdate[Annotated[int, Field(ge=1, le=168)]] = Field(
        default=None, description=cadence.INTERVAL_DESCRIPTION
    )
    pull_cap_hours: Annotated[int, Field(ge=1, le=168)] | None = Field(
        default=None, description=cadence.CAP_DESCRIPTION
    )

    def cap(self) -> CapChange | None:
        """The cap the body sets, if it sets one."""
        if "pull_cap_hours" in self.model_fields_set:
            return CapChange(self.pull_cap_hours)
        if self.ingest_interval_hours is not None:
            return CapChange(self.ingest_interval_hours)
        return None


@router.post("/sources")
def create_source(body: SourceBody, user: AuthedUser = Depends(require_admin)) -> CatalogSource:
    if not body.name or not body.listings_url:
        raise refuse(400, "MISSING_FIELDS", "name and listings_url are required")
    cap = body.cap()
    return catalog.add(
        body.name,
        body.listings_url,
        description=body.description or "",
        active=body.active is not False,
        company=body.company,
        title_pattern=body.title_pattern,
        cap_hours=cap.hours if cap else None,
    )


@router.delete("/sources/{name}")
def delete_source(
    name: str, force: bool = False, user: AuthedUser = Depends(require_admin)
) -> SourceDeleted:
    """Permanently remove a source. Refuses while anything still hangs off it.
    Jobs would be orphaned into a source that no longer exists, and there is no
    undo, so emptiness is proven rather than assumed. force=true is the
    deliberate override. Group memberships are always cleaned up, because a
    group pointing at a deleted source is silent debris."""
    attached = catalog.attached(name)
    if not force and any(attached.model_dump().values()):
        raise refuse(
            409,
            "SOURCE_IN_USE",
            f"{name} still has {attached.jobs} jobs, "
            f"{attached.subscribers} subscribers, {attached.board_rows} board rows, "
            f"{attached.managed_boards} managed boards",
            attached=attached.model_dump(),
        )
    # One commit for both owners: a managed board that read the source moves
    # to a new revision as the source leaves, so no run projects the old set.
    with db.transaction():
        managed_boards.lose_source(name)
        catalog.remove(name)
    return SourceDeleted(ok=True, deleted=name, was_attached=attached)


@router.get("/sources/{name}")
def get_source(name: str, user: AuthedUser = Depends(require_admin)) -> CatalogSource:
    """One source as stored, title_pattern included; the list shape omits it."""
    source = catalog.get(name)
    if source is None:
        raise refuse(404, "NOT_FOUND", "unknown source")
    return source


@router.patch("/sources/{name}")
def patch_source(
    name: str, body: SourceBody, user: AuthedUser = Depends(require_admin)
) -> CatalogSource:
    changes = body.model_dump(
        exclude_unset=True, exclude={"name", "ingest_interval_hours", "pull_cap_hours"}
    )
    return catalog.edit(name, changes, body.cap())
