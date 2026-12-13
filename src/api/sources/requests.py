"""Requests for boards the catalog does not have: the one writer of
`source_requests`.

A person asks for a board by its link, with a note; an administrator answers
by marking it added or dismissed. A resolved request keeps its row, so the
same board is not added twice.
"""

from __future__ import annotations

import datetime

from pydantic import BaseModel

from api import db
from api.problem import refuse

# What an administrator can answer a request with.
RESOLUTIONS = ("added", "dismissed")


class NewSourceRequest(BaseModel):
    """The receipt for a board someone asked for. Narrower than the row the
    list returns: a request a moment old has no resolution, and shipping the
    resolution fields as nulls would say it was looked at and left."""

    id: int
    url: str
    note: str
    status: str
    created_at: datetime.datetime


class SourceRequestResolved(BaseModel):
    id: int
    status: str


def ask(user_id: int, url: str, note: str) -> NewSourceRequest:
    """Record that the person asked for the board at `url`."""
    if not url.startswith(("http://", "https://")):
        raise refuse(400, "INVALID_URL", "the board link must be a URL")
    row = db.query_one_as(
        NewSourceRequest,
        "INSERT INTO source_requests (user_id, url, note) VALUES (%s, %s, %s) "
        "RETURNING id, url, note, status, created_at",
        (user_id, url, note),
    )
    # An INSERT that did not raise returned its row.
    assert row
    return row


def resolve(request_id: int, action: str, note: str) -> SourceRequestResolved:
    """Answer a request with one of RESOLUTIONS; an empty note is none."""
    if action not in RESOLUTIONS:
        raise refuse(400, "INVALID_ACTION", "action must be added or dismissed")
    row = db.query_one_as(
        SourceRequestResolved,
        "UPDATE source_requests SET status = %s, resolution_note = %s, resolved_at = now() "
        "WHERE id = %s RETURNING id, status",
        (action, note or None, request_id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown request")
    return row
