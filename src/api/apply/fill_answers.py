"""A fill's rows in `application_fills`: opening one for a form, linking it
to the posting it applies to, and the answers to its fields. Submitting one
is `submissions`.

Answer intent is serialized without holding a transaction across model
calls. Each field of an application fill keeps an `answer_revision` that every
edit and generated answer advances. Generating answers is reserve, call the
model outside any transaction, then complete: `reserve` stamps the fields
with a generation token, and `complete` writes only to fields still holding
it, so an edit made while the model ran is never overwritten.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from api import db
from api.apply.fields import ResolvedField
from api.problem import refuse


def read(user_id: int, fill_id: int, *, lock: bool = False) -> dict[str, Any]:
    """The person's fill, optionally locked, or a 404."""
    row = db.query_one(
        "SELECT id, job_id, fields, submitted_at FROM application_fills "
        "WHERE id = %s AND user_id = %s" + (" FOR UPDATE" if lock else ""),
        (fill_id, user_id),
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown fill")
    return row


def open_fill(
    user_id: int,
    url: str,
    job_id: int | None,
    fields: list[ResolvedField],
    *,
    fill_id: int | None,
    resume_open: bool,
) -> tuple[int, bool]:
    """The fill these resolved fields go on, and whether it was already open.

    They join open fill `fill_id` when the extension names one (a form
    reveals fields as it is filled, and they belong on the same row), or,
    when `resume_open`, the newest open fill on this url and posting that
    already holds them. Otherwise they open a new fill."""
    with db.transaction():
        open_row = (
            db.query_one(
                "SELECT id, fields FROM application_fills WHERE id = %s AND user_id = %s "
                "AND submitted_at IS NULL AND superseded_by IS NULL AND url = %s FOR UPDATE",
                (fill_id, user_id, url),
            )
            if fill_id is not None
            else None
        )
        if open_row is None and fill_id is None and resume_open and fields:
            open_row = db.query_one(
                "SELECT id, fields FROM application_fills WHERE user_id = %s AND url = %s "
                "AND job_id IS NOT DISTINCT FROM %s AND submitted_at IS NULL "
                "AND fields @> %s::jsonb ORDER BY id DESC LIMIT 1 FOR UPDATE",
                (
                    user_id,
                    url,
                    job_id,
                    db.jsonb([{"key": f.key, "label": f.label, "kind": f.kind} for f in fields]),
                ),
            )
        if open_row:
            have = {f["key"] for f in open_row["fields"]}
            merged = [*open_row["fields"], *[f.model_dump() for f in fields if f.key not in have]]
            db.execute(
                "UPDATE application_fills SET fields = %s WHERE id = %s",
                (db.jsonb(merged), open_row["id"]),
            )
            return open_row["id"], True
        row = db.query_one(
            "INSERT INTO application_fills (user_id, job_id, url, host, fields) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (
                user_id,
                job_id,
                url,
                urlsplit(url).netloc,
                db.jsonb([f.model_dump() for f in fields]),
            ),
        )
        assert row
        return row["id"], False


def link_posting(
    user_id: int, fill_id: int, url: str, save_posting: Callable[[str], dict[str, Any]]
) -> dict[str, Any]:
    """Link an open fill to the posting it applies to, saved on the person's
    board. `save_posting(url)` saves the posting at a url and returns it with
    its `job_id`; it runs in this transaction with the fill locked. A fill
    that already names a posting saves that posting's url rather than `url`.
    A 404 when the fill is not theirs, a 409 once it is submitted."""
    with db.transaction():
        locked = db.query_one(
            "SELECT job_id, submitted_at, superseded_by FROM application_fills "
            "WHERE id = %s AND user_id = %s FOR UPDATE",
            (fill_id, user_id),
        )
        if not locked:
            raise refuse(404, "NOT_FOUND", "unknown fill")
        if locked["submitted_at"] is not None or locked["superseded_by"] is not None:
            raise refuse(409, "FILL_SUBMITTED", "This application was already submitted.")
        if locked["job_id"] is not None:
            existing = db.query_one("SELECT url FROM jobs WHERE id = %s", (locked["job_id"],))
            if existing:
                url = existing["url"]
        saved = save_posting(url)
        db.execute(
            "UPDATE application_fills SET job_id = %s WHERE id = %s", (saved["job_id"], fill_id)
        )
    return saved


def _refuse_submitted(row: dict[str, Any]) -> None:
    if row["submitted_at"] is not None:
        raise refuse(409, "FILL_SUBMITTED", "This application was submitted and cannot be edited.")


def _write(row: dict[str, Any]) -> None:
    db.execute(
        "UPDATE application_fills SET fields = %s WHERE id = %s",
        (db.jsonb(row["fields"]), row["id"]),
    )


def _history(field: dict[str, Any], kind: str, **values: Any) -> None:
    field.setdefault("answer_history", []).append(
        {"kind": kind, "at": datetime.now(UTC).isoformat(), **values}
    )


def edit(user_id: int, fill_id: int, key: str, revision: int, value: str, feedback: str) -> dict:
    """Save a person's reviewed value for one field, refusing an edit made
    against an older revision. Cancels any generation in flight for it."""
    with db.transaction():
        row = read(user_id, fill_id, lock=True)
        _refuse_submitted(row)
        field = next((f for f in row["fields"] if f["key"] == key), None)
        if field is None:
            raise refuse(404, "NOT_FOUND", "unknown field")
        if field.get("answer_revision", 0) != revision:
            raise refuse(409, "ANSWER_CHANGED", "The answer changed. Reload it before saving.")
        field["answer_revision"] = revision + 1
        field.pop("answer_generation", None)
        field["review_value"] = value
        field["feedback"] = feedback
        _history(field, "edit", value=value, feedback=feedback)
        _write(row)
        return field


def approve(user_id: int, fill_id: int, key: str, revision: int) -> dict:
    """Record that the person read a model's answer and kept it, against the
    revision they read. The approval is appended to the field's history with
    the value, the revision and the model, beside every edit and draft before
    it; a later edit appends its own entry and overwrites nothing. These are
    the labelled examples the drafter is measured against (tools.evaluation.answer_eval)."""
    with db.transaction():
        row = read(user_id, fill_id, lock=True)
        _refuse_submitted(row)
        field = next((f for f in row["fields"] if f["key"] == key), None)
        if field is None:
            raise refuse(404, "NOT_FOUND", "unknown field")
        if field.get("answer_revision", 0) != revision:
            raise refuse(409, "ANSWER_CHANGED", "The answer changed. Reload it before approving.")
        value = (
            field.get("review_value")
            if field.get("review_value") is not None
            else field.get("value")
        )
        field["approved_revision"] = revision
        _history(field, "approved", value=value, revision=revision, model=field.get("ai_model"))
        _write(row)
        return field


def reserve(
    user_id: int,
    fill_id: int,
    keys: list[str],
    job_id: int | None,
    *,
    expected_revision: int | None = None,
) -> tuple[str, dict]:
    """Stamp `keys` with a new generation token before the model is called.
    Returns the token and a copy of each reserved field."""
    with db.transaction():
        row = read(user_id, fill_id, lock=True)
        _refuse_submitted(row)
        if row["job_id"] != job_id:
            raise refuse(409, "FILL_JOB_CHANGED", "The request does not match this application.")
        by_key = {f["key"]: f for f in row["fields"]}
        if len(set(keys)) != len(keys) or any(k not in by_key for k in keys):
            raise refuse(422, "INVALID_FIELDS", "Fields must be unique and belong to this fill.")
        if expected_revision is not None and any(
            by_key[k].get("answer_revision", 0) != expected_revision for k in keys
        ):
            raise refuse(409, "ANSWER_CHANGED", "A newer edit superseded this request.")
        token = uuid4().hex
        for key in keys:
            by_key[key]["answer_generation"] = token
        _write(row)
        return token, {key: dict(by_key[key]) for key in keys}


def complete(
    user_id: int,
    fill_id: int,
    token: str,
    keys: list[str],
    answers: dict,
    raw: dict,
    skipped: list[str],
    *,
    review_only: bool,
    model: str | None = None,
) -> bool:
    """Write generated answers to the fields still holding `token`. False,
    writing nothing, when the fill was submitted or any field was edited or
    reserved again since."""
    with db.transaction():
        row = read(user_id, fill_id, lock=True)
        by_key = {f["key"]: f for f in row["fields"]}
        if row["submitted_at"] is not None or any(
            by_key.get(key, {}).get("answer_generation") != token for key in keys
        ):
            return False
        for key in keys:
            field = by_key[key]
            field.pop("answer_generation", None)
            if key in raw:
                field["ai_answer"] = raw[key]
                field["ai_model"] = model
                _history(
                    field,
                    "generated",
                    value=raw[key],
                    feedback=field.get("feedback", ""),
                    model=model,
                )
            if key in answers:
                if review_only:
                    field["review_value"] = answers[key]
                else:
                    field.update(rung="ai", value=answers[key])
            if key in skipped:
                field["never_ai"] = True
            field["answer_revision"] = field.get("answer_revision", 0) + 1
        _write(row)
        return True
