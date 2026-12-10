"""The starter catalog: public boards a new instance can add in one step.

A fresh instance has no sources, and nothing pulls until an administrator
adds some. `starter_catalog.toml` beside this module is a reviewed list of
well-known employers' public boards, one per line: the source name, the
company, and the listings URL in the form its format's reader accepts. Each
was pulled with the format's own reader before it was listed (the pull
request that changed the file records when). The administrator's onboarding
adds them through POST, which writes through the same path as a single
create (`catalog.insert_source`) and is idempotent: a board some source
already reads is left as it is, so calling it twice adds each board once.

Every catalog board, added or already present, is put in one bundle, so a
person can follow them together; a board that reaches nobody is pulled for
nobody (docs/agents/sources-and-boards.md, "A switched-on board must reach
someone").
"""

from __future__ import annotations

import functools
import tomllib
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, source_selection
from api.identity import AuthedUser
from api.routers.admin.shared import require_admin
from api.routers.source_management.catalog import insert_source
from core.fetching.boards import formats

router = APIRouter()

CATALOG_FILE = Path(__file__).with_name("starter_catalog.toml")
BUNDLE = "Starter catalog"
DESCRIPTION = "Starter catalog"


class StarterBoard(BaseModel):
    name: str
    company: str
    listings_url: str
    kind: str


@functools.cache
def catalog() -> tuple[StarterBoard, ...]:
    with CATALOG_FILE.open("rb") as f:
        rows = tomllib.load(f)["boards"]
    return tuple(StarterBoard(**row, kind=formats.kind(row["listings_url"])) for row in rows)


class StarterEntry(StarterBoard):
    """One catalog board on this instance. `missing`: no source reads the
    board and its name is free, so POST adds it. `added`: no source read the board
    and one now does under the catalog's name. `present`: a source already
    reads it (`source` names it, switched on or off as it was). `name_taken`:
    no source reads the board, but its catalog name belongs to a source that
    reads another board, so it was not added."""

    status: Literal["missing", "added", "present", "name_taken"]
    source: str | None


class StarterCatalog(BaseModel):
    """The whole catalog: a file in the repository of a few dozen rows, so it
    is one response rather than a list to page through."""

    bundle: str
    entries: list[StarterEntry]


def _entries(added: frozenset[str] = frozenset()) -> list[StarterEntry]:
    """Each catalog board against the sources table. A board is read by a
    source whose URL matches without regard to case, as
    `catalog.check_one_active_per_board` compares them."""
    rows = catalog()
    readers = {
        r["url"]: r["source"]
        for r in db.query(
            "SELECT DISTINCT ON (c.url) c.url, s.name AS source "
            "FROM unnest(%(urls)s::text[]) c(url) "
            "JOIN sources s ON lower(s.listings_url) = lower(c.url) "
            "ORDER BY c.url, s.name = ANY(%(names)s) DESC, s.active DESC, s.name",
            {"urls": [b.listings_url for b in rows], "names": [b.name for b in rows]},
        )
    }
    taken = {
        r["name"]
        for r in db.query(
            "SELECT name FROM sources WHERE name = ANY(%s)", ([b.name for b in rows],)
        )
    }
    entries = []
    for board in rows:
        source = readers.get(board.listings_url)
        if source is not None:
            status = "added" if board.name in added else "present"
        elif board.name in taken:
            status = "name_taken"
        else:
            status = "missing"
        entries.append(StarterEntry(**board.model_dump(), status=status, source=source))
    return entries


@router.get("/sources/starter-catalog")
def get_starter_catalog(user: AuthedUser = Depends(require_admin)) -> StarterCatalog:
    """The catalog and which of its boards this instance already reads."""
    return StarterCatalog(bundle=BUNDLE, entries=_entries())


@router.post("/sources/starter-catalog")
def add_starter_catalog(user: AuthedUser = Depends(require_admin)) -> StarterCatalog:
    """Add every catalog board no source reads yet, switched on, and put every
    board the catalog reaches in its bundle. One transaction under one lock,
    so two calls at once add each board once."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('starter_catalog', 0))")
        added = set()
        for entry in _entries():
            if entry.status == "missing":
                insert_source(
                    entry.name,
                    entry.listings_url,
                    description=DESCRIPTION,
                    company=entry.company,
                )
                added.add(entry.name)
        entries = _entries(frozenset(added))
        group = db.query_one("SELECT members FROM source_groups WHERE name = %s", (BUNDLE,))
        members = list(group["members"]) if group else []
        reached = [e.source for e in entries if e.source and e.source not in members]
        if reached or group is None:
            source_selection.save_group(
                BUNDLE, members + reached, DESCRIPTION if group is None else None, None
            )
    return StarterCatalog(bundle=BUNDLE, entries=entries)
