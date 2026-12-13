"""Bulk changes to source activity and ingest interval."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.identity import AuthedUser
from api.routers.admin.shared import require_admin
from api.sources import cadence, catalog

router = APIRouter()


class SourcesSwitched(BaseModel):
    """What was asked for, what the selection resolved to, and which rows
    actually moved. `selected` and `changed` differ by the rows that already
    held the value, and by copies of a board another active source reads,
    which a switch on leaves off."""

    active: bool | None
    # The cap set, as asked; null when the switch set none.
    ingest_interval_hours: int | None
    selected: list[str]
    changed: list[str]


class SourceSwitchBody(BaseModel):
    # What to set on the selection: the on/off flag, "pull at least every N
    # hours" (a cap on the computed interval, api.sources.cadence), or both. At
    # least one. A cap is cleared one source at a time, by PATCH.
    active: bool | None = None
    ingest_interval_hours: int | None = Field(
        default=None, ge=1, le=168, description=cadence.CAP_DESCRIPTION
    )
    # Any combination; the selection is their union. A kind is the board format
    # read off the listings URL (core.fetching.boards.formats.kind), a group is
    # a source bundle.
    kind: str | None = None
    group: str | None = None
    names: list[str] | None = None


@router.post("/sources/switch")
def switch_sources(
    body: SourceSwitchBody, user: AuthedUser = Depends(require_admin)
) -> SourcesSwitched:
    """One write sets a whole category of boards: on or off, and how often
    at least they are pulled.

    sources.active is already the switch that stops both the scrape and the AI
    spend on a board's postings (SUBSCRIBED_SOURCE in core/store.py), and
    ingest_interval_hours caps the interval the scheduler computes
    (api.sources.cadence), so a category is a way
    of SELECTING rows for those writes, not a second layer of state. Every row
    shows its own values afterwards, and nothing is overridden silently. The
    top level is the format (all Workday boards), the level below is a bundle
    (the quant firms), and names catch the rest.
    """
    switched = catalog.switch(
        names=body.names or [],
        kind=body.kind,
        group=body.group,
        active=body.active,
        cap_hours=body.ingest_interval_hours,
    )
    return SourcesSwitched(
        active=body.active,
        ingest_interval_hours=body.ingest_interval_hours,
        selected=switched.selected,
        changed=switched.changed,
    )
