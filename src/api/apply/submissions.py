"""Which fill a submit belongs to, and how a submitted fill's fields compare
with what the person finally sent.

A submit that arrives on an open fill with no fields belongs to the newest
earlier open fill with fields on the same url, the one holding what was
filled. The extension opens such an empty fill when it mistakes a form
change for a new page; until #1268 a Greenhouse dropdown that removed a
hidden input did exactly that.

A zero-field fill whose submission moved names the fill it moved to in
`superseded_by` and keeps no `submitted_at` or `application_id` of its own.
Every reader counts submitted fills by `submitted_at`, so each counts the
submission once, on the fill that has the fields. The row itself stays.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from api import db
from api.resumes.attachment import attached_name


def _filled_sibling(user_id: int, url: str, before_id: int) -> int | None:
    """The newest earlier open fill with fields for this person and url."""
    row = db.query_one(
        "SELECT id FROM application_fills WHERE user_id = %s AND url = %s AND id < %s "
        "AND submitted_at IS NULL AND jsonb_array_length(fields) > 0 "
        "ORDER BY id DESC LIMIT 1 FOR UPDATE",
        (user_id, url, before_id),
    )
    return row["id"] if row else None


def target(user_id: int, fill: dict[str, Any]) -> int:
    """The fill a submit of `fill` records on. The caller holds `fill`
    locked, with its id, url, fields, submitted_at and superseded_by.

    A zero-field open fill with a filled open sibling is marked superseded
    by that sibling, and the sibling is the target."""
    if fill["superseded_by"] is not None:
        return fill["superseded_by"]
    if fill["submitted_at"] is not None or fill["fields"]:
        return fill["id"]
    sibling = _filled_sibling(user_id, fill["url"], fill["id"])
    if sibling is None:
        return fill["id"]
    db.execute(
        "UPDATE application_fills SET superseded_by = %s WHERE id = %s", (sibling, fill["id"])
    )
    return sibling


def _resume_id(entry: dict[str, Any]) -> int | None:
    """The resume a file field was filled with: the resolver writes its id
    as the field's value on the `resume` rung."""
    value = str(entry.get("value") or "")
    if entry.get("kind") != "file" or entry.get("rung") != "resume" or not value.isdigit():
        return None
    return int(value)


def resume_names(user_id: int, entries: Iterable[dict[str, Any]]) -> dict[int, str]:
    """The attached file name of each resume these entries were filled with."""
    ids = {rid for e in entries if (rid := _resume_id(e)) is not None}
    if not ids:
        return {}
    rows = db.query(
        "SELECT id, filename FROM user_resumes WHERE user_id = %s AND id = ANY(%s)",
        (user_id, sorted(ids)),
    )
    return {r["id"]: attached_name(r["filename"]) for r in rows}


def changed(entry: dict[str, Any], names: dict[int, str]) -> bool | None:
    """Whether the person changed what was filled, or None when it cannot
    be told: the submit read no final for the field.

    A resume field holds the resume's id and its final is the attached file
    name, so it is unchanged when that name is the resume's. A resume whose
    name cannot be found, or a final the extension did not read, is unknown."""
    if "final" not in entry:
        return None
    final = entry["final"]
    rid = _resume_id(entry)
    if rid is not None:
        name = names.get(rid)
        if name is None or final is None:
            return None
        return final != name
    return (final or "") != (entry.get("value") or "")
