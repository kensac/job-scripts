"""Recording a submit: which fill it belongs to, how the fill's fields
compare with what the person finally sent, the answers it keeps or reuses
from the bank, and the application it records.

The answers are read twice. When the person clicks submit, `observe` puts
what the form held on the fill and the bank learns from it; when the site
confirms, `submit` does it again and records the application. The bank
cannot wait for the confirmation: the extension recognises a site's
"thanks for applying" page by its wording, and 67 of the owner's filled
forms from 2026-11-01 to 12-24 never reached it, so everything typed on them
was lost (7 of those were marked submitted on the board by hand).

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

import datetime
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from api import applications, db
from api.apply import answer_bank
from api.apply.rules import posting_specific
from api.problem import refuse
from api.resumes.attachment import attached_name
from core.fetching import forms

_LOCK_FILL = (
    "SELECT id, job_id, url, fields, submitted_at, superseded_by FROM application_fills "
    "WHERE id = %s AND user_id = %s FOR UPDATE"
)


@dataclass(frozen=True)
class Final:
    """What the person sent for one field, and whether to keep it in the bank."""

    value: str | None
    remember: bool


@dataclass(frozen=True)
class Submission:
    """A recorded submit. `job_id` is the posting the fill names; `board_job_id`
    the board row the submit moved, None when it moved none; `recorded` is
    False when the fill had already been submitted and nothing was written."""

    job_id: int | None
    board_job_id: int | None
    fields: list[dict[str, Any]]
    recorded: bool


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


def _record_fields(
    user_id: int,
    filled: list[dict[str, Any]],
    finals: Mapping[str, Final],
    *,
    count_uses: bool,
) -> list[dict[str, Any]]:
    """Each filled field beside the value finally sent, keeping in the bank
    what the person asked to remember. With `count_uses`, a bank answer sent
    unchanged is counted as used: a submit counts it, a click that the site
    may yet refuse does not."""
    names = resume_names(user_id, filled)
    fields = []
    for read in filled:
        sent = finals.get(read["key"])
        final = sent.value if sent else read.get("value")
        entry = {**read, "final": final}
        entry["changed"] = changed(entry, names)
        fields.append(entry)
        if (
            sent
            and sent.remember
            and final
            and entry["kind"] != "file"
            and entry["label"]
            and not posting_specific(entry["label"])
        ):
            answer_bank.remember(user_id, entry["label"], entry["kind"], final)
        elif count_uses and entry["rung"] == "bank" and not entry["changed"]:
            answer_bank.record_use(user_id, entry["label"])
    return fields


def _lock_target(user_id: int, fill_id: int) -> dict[str, Any]:
    """The fill a submit of `fill_id` records on, locked. A 404 when the
    fill is not theirs. An empty fill left by a form the extension lost
    track of records onto the earlier fill that holds the fields."""
    fill = db.query_one(_LOCK_FILL, (fill_id, user_id))
    if not fill:
        raise refuse(404, "NOT_FOUND", "unknown fill")
    target_id = target(user_id, fill)
    if target_id != fill["id"]:
        fill = db.query_one(_LOCK_FILL, (target_id, user_id))
        assert fill is not None
    return fill


def observe(user_id: int, fill_id: int, finals: Mapping[str, Final]) -> None:
    """The person clicked submit on fill `fill_id`: put what the form held
    on each field and let the bank learn from it, before the site has
    confirmed anything. Nothing is marked submitted. A fill already
    submitted is left as it is. A 404 when the fill is not theirs."""
    with db.transaction():
        fill = _lock_target(user_id, fill_id)
        if fill["submitted_at"] is not None or not fill["fields"]:
            return
        fields = _record_fields(user_id, fill["fields"], finals, count_uses=False)
        db.execute(
            "UPDATE application_fills SET fields = %s WHERE id = %s",
            (db.jsonb(fields), fill["id"]),
        )


def _record_application(
    user_id: int,
    fill: dict[str, Any],
    submitted_at: datetime.datetime,
    put_on_board: Callable[[int], bool],
) -> int | None:
    """Record the application on the board when the fill's posting can go
    there, and otherwise from the form url (none when the url names no
    employer). Returns the board row's posting, or None."""
    job_id = fill["job_id"]
    if job_id is not None and not put_on_board(job_id):
        job_id = None
    if job_id is not None:
        application_id = applications.from_board(user_id, job_id, None, set_date=False)
    else:
        application_id = applications.from_form(user_id, forms.board_of(fill["url"]), submitted_at)
    if application_id is not None:
        db.execute(
            "UPDATE application_fills SET application_id = %s WHERE id = %s",
            (application_id, fill["id"]),
        )
    return job_id


def submit(
    user_id: int,
    fill_id: int,
    finals: Mapping[str, Final],
    *,
    put_on_board: Callable[[int], bool],
) -> Submission:
    """Record that the person submitted fill `fill_id`, in one transaction:
    every field's final value beside what was filled, the bank, the
    submission time and the application. A 404 when the fill is not theirs.

    `put_on_board(job_id)` marks the posting submitted on the person's board,
    without publishing, inside this transaction; it returns False when the
    posting is not one they may touch, and the application is then recorded
    from the form url. The caller publishes the board row after."""
    with db.transaction():
        fill = _lock_target(user_id, fill_id)
        if fill["submitted_at"] is not None:
            return Submission(fill["job_id"], None, fill["fields"], recorded=False)
        fields = _record_fields(user_id, fill["fields"], finals, count_uses=True)
        submitted = db.query_one(
            "UPDATE application_fills SET fields = %s, submitted_at = now() WHERE id = %s "
            "RETURNING submitted_at",
            (db.jsonb(fields), fill["id"]),
        )
        assert submitted is not None
        board_job_id = _record_application(user_id, fill, submitted["submitted_at"], put_on_board)
    return Submission(fill["job_id"], board_job_id, fields, recorded=True)
