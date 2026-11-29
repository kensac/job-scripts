"""A person's background: their own write-ups of the work behind the resume.

A resume holds one line per project. The questions on an application form
ask for the paragraph behind the line ("a project you're proud of", "your
open-source work", "how you use AI day to day"), and a draft written from the
line alone either repeats the same few bullets or comes back empty. Each
entry is one project, role or story in the person's words, kept whole and
handed to every draft beside the resume (api.apply.drafting).

The routes are api.routers.apply_routes.background; this module owns the
rows, so the drafter and the routes read the same shape.
"""

from __future__ import annotations

import datetime
from typing import Literal

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from api import db

Kind = Literal["project", "experience", "story", "other"]

# Bounds on what one write carries, not on what is kept: a body at the bound
# is stored and drafted from whole. 20,000 characters is a long page, ten
# times the longest write-up a question needs.
MAX_BODY_CHARS = 20_000
MAX_TITLE_CHARS = 200

_COLS = "id, kind, title, url, period, body, created_at, updated_at"


class BackgroundEntryIn(BaseModel):
    kind: Kind = "project"
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    # Where a reader can see the work: a repository, a site, a paper.
    url: str | None = Field(default=None, max_length=2000)
    # When, in the person's own words: "2025-03 to now", "Summer 2024".
    period: str | None = Field(default=None, max_length=100)
    body: str = Field(min_length=1, max_length=MAX_BODY_CHARS)


class BackgroundEntry(BackgroundEntryIn):
    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


def _clean(entry: BackgroundEntryIn) -> tuple[str, str, str | None, str | None, str]:
    return (
        entry.kind,
        entry.title.strip(),
        (entry.url or "").strip() or None,
        (entry.period or "").strip() or None,
        entry.body.strip(),
    )


def entries(user_id: int) -> list[BackgroundEntry]:
    """Every entry, in the order the person added them: what a draft reads."""
    return db.query_as(
        BackgroundEntry,
        f"SELECT {_COLS} FROM background_entries WHERE user_id = %s ORDER BY id",
        (user_id,),
    )


def page(user_id: int, first: int, after_id: int | None) -> tuple[list[BackgroundEntry], bool, int]:
    """The `first` entries after `after_id`, whether more follow, and the total."""
    rows = db.query_as(
        BackgroundEntry,
        f"SELECT {_COLS} FROM background_entries WHERE user_id = %s AND id > %s "
        "ORDER BY id LIMIT %s",
        (user_id, after_id or 0, first + 1),
    )
    total = db.query_one(
        "SELECT count(*) AS n FROM background_entries WHERE user_id = %s", (user_id,)
    )
    return rows[:first], len(rows) > first, int(total["n"]) if total else 0


def create(user_id: int, entry: BackgroundEntryIn) -> BackgroundEntry | None:
    """The new entry, or None when the person already has one by that title."""
    return db.query_one_as(
        BackgroundEntry,
        "INSERT INTO background_entries (user_id, kind, title, url, period, body) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (user_id, title) DO NOTHING "
        f"RETURNING {_COLS}",
        (user_id, *_clean(entry)),
    )


class TitleTaken(Exception):
    """Another of the person's entries already has this title."""


def replace(user_id: int, entry_id: int, entry: BackgroundEntryIn) -> BackgroundEntry | None:
    """The entry as replaced, or None when the person has no such entry.
    Raises TitleTaken when another of their entries has the new title."""
    try:
        return db.query_one_as(
            BackgroundEntry,
            "UPDATE background_entries SET kind = %s, title = %s, url = %s, period = %s, "
            "body = %s, updated_at = now() WHERE user_id = %s AND id = %s "
            f"RETURNING {_COLS}",
            (*_clean(entry), user_id, entry_id),
        )
    except UniqueViolation as exc:
        raise TitleTaken from exc


def delete(user_id: int, entry_id: int) -> bool:
    return (
        db.query_one(
            "DELETE FROM background_entries WHERE user_id = %s AND id = %s RETURNING id",
            (user_id, entry_id),
        )
        is not None
    )
