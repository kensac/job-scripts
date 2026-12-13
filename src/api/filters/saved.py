"""A person's saved filters: the one writer of `user_filters`.

Every row is written here, under one set of rules: `on_ambiguous` is one of
`core.filters.ON_AMBIGUOUS_VALUES`, a person's filter names are unique, one
filter is enabled at a time, and `prompt_hash` is computed from the prompt
and `on_ambiguous` alone. A write locks the person's user row first, so two
requests cannot both pass a check. After a write, a filter that now needs
judging is run (`runs.start_on_change`) and the person's board is refreshed.
"""

from __future__ import annotations

import datetime

from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from api import db
from api.board import visibility
from api.filters import runs
from api.identity import AuthedUser
from api.models import FilterCreate, FilterPatch
from api.problem import refuse
from core.filters import ON_AMBIGUOUS_VALUES, compute_filter_hash

FILTER_COLS = (
    "id, name, prompt, on_ambiguous, fail_closed, enabled, prompt_hash, preset_id, "
    "created_at, updated_at"
)


class Filter(BaseModel):
    """`FILTER_COLS`, in types. `preset_id` names the preset it was adopted
    from and is null for one written by hand; `prompt_hash` is what a verdict
    is keyed by, which is why two people on the same preset share verdicts."""

    id: int
    name: str
    prompt: str
    on_ambiguous: str
    fail_closed: bool
    enabled: bool
    prompt_hash: str
    preset_id: int | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class SavedFilter(Filter):
    """A filter as it stands after a write, with what the write set running.

    `run_blocked` is why nothing was queued: a budget reason, or DEFERRED
    when the hourly sweep will judge the board instead of this request.
    """

    task_id: int | None
    run_blocked: str | None
    run_blocked_message: str | None


def lock_person(user_id: int) -> None:
    """Serialise this person's filter writes; call inside the transaction."""
    db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def _validate_ambiguous(value: str) -> str:
    if value not in ON_AMBIGUOUS_VALUES:
        raise refuse(
            400, "INVALID_ON_AMBIGUOUS", f"on_ambiguous must be one of {ON_AMBIGUOUS_VALUES}"
        )
    return value


def refuse_second_enabled(user_id: int, except_id: int | None = None) -> None:
    """One enabled filter per person (2026-09-08): a new account's
    three filters judged the whole catalog three times over, and one prompt
    can hold every condition. Enabling a second is refused with the name of
    the one that is on, so the person folds the two into one."""
    other = db.query_one(
        "SELECT id, name FROM user_filters WHERE user_id = %s AND enabled "
        "AND (%s::bigint IS NULL OR id <> %s) ORDER BY id LIMIT 1",
        (user_id, except_id, except_id),
    )
    if other:
        raise refuse(
            409,
            "ONE_FILTER",
            f'One filter runs at a time, and "{other["name"]}" is on. '
            "Turn it off first, or fold this into it: one prompt can hold "
            "every condition you want.",
            enabled_filter_id=other["id"],
        )


def add(
    user_id: int,
    *,
    name: str,
    prompt: str,
    on_ambiguous: str,
    fail_closed: bool,
    enabled: bool,
    preset_id: int | None = None,
) -> Filter:
    """Insert a filter whose checks the caller has made, in its transaction."""
    row = db.query_one_as(
        Filter,
        f"""
        INSERT INTO user_filters
            (user_id, name, prompt, on_ambiguous, fail_closed, enabled, prompt_hash, preset_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING {FILTER_COLS}
        """,
        (
            user_id,
            name,
            prompt,
            on_ambiguous,
            fail_closed,
            enabled,
            compute_filter_hash(prompt, on_ambiguous),
            preset_id,
        ),
    )
    assert row is not None
    return row


def after_change(user: AuthedUser, row: Filter, previous: Filter | None) -> SavedFilter:
    """Run a filter whose judgement the write changed, and refresh the board.

    Call after the write's transaction commits, so the run sees the row."""
    needs_judgement = row.enabled and (
        previous is None or not previous.enabled or row.prompt_hash != previous.prompt_hash
    )
    task_id, blocked = runs.start_on_change(user, row.id) if needs_judgement else (None, None)
    visibility.request_refresh(user.id)
    return SavedFilter(
        **row.model_dump(),
        task_id=task_id,
        run_blocked=blocked,
        run_blocked_message=runs.blocked_message(user, blocked) if blocked else None,
    )


def create(user: AuthedUser, body: FilterCreate) -> SavedFilter:
    with db.transaction():
        lock_person(user.id)
        _validate_ambiguous(body.on_ambiguous)
        if db.query_one(
            "SELECT id FROM user_filters WHERE user_id = %s AND name = %s",
            (user.id, body.name),
        ):
            raise refuse(409, "DUPLICATE_NAME", "filter name already exists")
        if body.enabled:
            refuse_second_enabled(user.id)
        row = add(
            user.id,
            name=body.name,
            prompt=body.prompt,
            on_ambiguous=body.on_ambiguous,
            fail_closed=body.fail_closed,
            enabled=body.enabled,
        )
    return after_change(user, row, None)


def update(user: AuthedUser, filter_id: int, body: FilterPatch) -> SavedFilter:
    with db.transaction():
        lock_person(user.id)
        # The columns, not a star: this row is compared against the one the
        # update returns, and a star and the shape reading it drift in silence.
        existing = db.query_one_as(
            Filter,
            f"SELECT {FILTER_COLS} FROM user_filters WHERE id = %s AND user_id = %s",
            (filter_id, user.id),
        )
        if not existing:
            raise refuse(404, "NOT_FOUND", "unknown filter")
        fields = body.model_dump(exclude_unset=True)
        if not fields:
            raise refuse(400, "EMPTY_PATCH", "no fields to update")
        if "on_ambiguous" in fields:
            _validate_ambiguous(fields["on_ambiguous"])
        if fields.get("enabled") and not existing.enabled:
            refuse_second_enabled(user.id, filter_id)
        prompt = fields.get("prompt", existing.prompt)
        on_ambiguous = fields.get("on_ambiguous", existing.on_ambiguous)
        fields["prompt_hash"] = compute_filter_hash(prompt, on_ambiguous)
        cols = ", ".join(f"{k} = %({k})s" for k in fields)
        try:
            row = db.query_one_as(
                Filter,
                f"UPDATE user_filters SET {cols}, updated_at = now() "
                f"WHERE id = %(fid)s AND user_id = %(uid)s RETURNING {FILTER_COLS}",
                {"fid": filter_id, "uid": user.id, **fields},
            )
        except UniqueViolation as exc:
            # create pre-checks the name; renaming has to answer the same way
            # rather than letting user_filters_user_id_name_key escape as a 500.
            raise refuse(409, "DUPLICATE_NAME", "filter name already exists") from exc
        assert row is not None
    return after_change(user, row, existing)


def delete(user: AuthedUser, filter_id: int) -> None:
    db.execute("DELETE FROM user_filters WHERE id = %s AND user_id = %s", (filter_id, user.id))
    visibility.request_refresh(user.id)
