"""Starting a filter from a preset, and the shared preset library.

`filter_presets` is the library an administrator edits; adopting one copies
its prompt into the person's filters with `user_filters.preset_id` naming
where it came from. A search preset (`core.search_presets`) is the starting
point a first-run picker offers: applying one adds a filter holding its
prompt, sets the person's `for_you_scope` when it names one, and records the
answer. Either way the filter is written through `saved`, under the same
rules as one written by hand.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from api import db, user_settings
from api.filters import saved
from api.identity import AuthedUser
from api.problem import refuse
from api.updates import NonNullUpdate
from core import search_presets

# A person's answer to the first-run picker: a search preset's key, or "none".
Answer = Literal[search_presets.PresetKey, "none"]

# Every column of filter_presets, named once: each write returns a whole
# preset row as a FilterPreset.
PRESET_COLS = (
    "id, name, description, prompt, on_ambiguous, fail_closed, active, created_at, updated_at"
)


class FilterPreset(BaseModel):
    """A preset as stored: a prompt somebody can start a filter from, shared
    across everyone rather than owned by one person."""

    id: int
    name: str
    description: str
    prompt: str
    on_ambiguous: str
    fail_closed: bool
    active: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime


class PresetBody(BaseModel):
    name: NonNullUpdate[Annotated[str, Field(min_length=1, max_length=80)]] = None
    description: NonNullUpdate[Annotated[str, Field(max_length=500)]] = None
    prompt: NonNullUpdate[Annotated[str, Field(min_length=1, max_length=8000)]] = None
    on_ambiguous: NonNullUpdate[str] = None
    fail_closed: NonNullUpdate[bool] = None
    active: NonNullUpdate[bool] = None


def create(body: PresetBody) -> FilterPreset:
    if not body.name or not body.prompt:
        raise refuse(400, "MISSING_FIELDS", "name and prompt are required")
    if db.query_one("SELECT id FROM filter_presets WHERE name = %s", (body.name,)):
        raise refuse(409, "DUPLICATE_NAME", "preset name exists")
    row = db.query_one_as(
        FilterPreset,
        f"""
        INSERT INTO filter_presets (name, description, prompt, on_ambiguous, fail_closed, active)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING {PRESET_COLS}
        """,
        (
            body.name,
            body.description or "",
            body.prompt,
            body.on_ambiguous or "keep",
            bool(body.fail_closed),
            body.active if body.active is not None else True,
        ),
    )
    assert row is not None
    return row


def update(preset_id: int, body: PresetBody) -> FilterPreset:
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise refuse(400, "EMPTY_PATCH", "no fields to update")
    cols = ", ".join(f"{k} = %({k})s" for k in fields)
    row = db.query_one_as(
        FilterPreset,
        f"UPDATE filter_presets SET {cols}, updated_at = now() "
        f"WHERE id = %(pid)s RETURNING {PRESET_COLS}",
        {"pid": preset_id, **fields},
    )
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown preset")
    return row


def delete(preset_id: int) -> None:
    db.execute("DELETE FROM filter_presets WHERE id = %s", (preset_id,))


def adopt(user: AuthedUser, preset_id: int) -> saved.SavedFilter:
    """Add an active preset to the person's filters, enabled."""
    with db.transaction():
        saved.lock_person(user.id)
        preset = db.query_one_as(
            FilterPreset,
            f"SELECT {PRESET_COLS} FROM filter_presets WHERE id = %s AND active",
            (preset_id,),
        )
        if not preset:
            raise refuse(404, "NOT_FOUND", "unknown preset")
        # Adopted is a fact on the row (preset_id), not a guess from the name: a
        # renamed adopted filter is still adopted, and a hand-written filter that
        # happens to share the name still blocks, because the name is unique.
        if db.query_one(
            "SELECT id FROM user_filters WHERE user_id = %s AND (preset_id = %s OR name = %s)",
            (user.id, preset_id, preset.name),
        ):
            raise refuse(409, "ALREADY_ADOPTED", "this preset is already in your filters")
        saved.refuse_second_enabled(user.id)
        row = saved.add(
            user.id,
            name=preset.name,
            prompt=preset.prompt,
            on_ambiguous=preset.on_ambiguous,
            fail_closed=preset.fail_closed,
            enabled=True,
            preset_id=preset_id,
        )
    return saved.after_change(user, row, None)


def apply_search_preset(user: AuthedUser, answer: Answer) -> saved.SavedFilter | None:
    """Apply the search preset keyed `answer`, or record "none", and return
    the filter it added. The answer, the filter and the scope are written in
    one transaction or not at all (PUT /user/search-preset says the refusals)."""
    preset = search_presets.PRESETS.get(answer)
    row: saved.Filter | None = None
    with db.transaction():
        saved.lock_person(user.id)
        if preset is not None:
            if db.query_one(
                "SELECT id FROM user_filters WHERE user_id = %s AND name = %s",
                (user.id, preset.filter_name),
            ):
                raise refuse(
                    409,
                    "DUPLICATE_NAME",
                    f'You already have a filter named "{preset.filter_name}".',
                )
            saved.refuse_second_enabled(user.id)
            row = saved.add(
                user.id,
                name=preset.filter_name,
                prompt=preset.prompt,
                on_ambiguous=preset.on_ambiguous,
                fail_closed=False,
                enabled=True,
            )
            # A preset that ranks nothing leaves what For you ranks as it is.
            if preset.for_you_scope is not None:
                user_settings.save(
                    user.id,
                    user_settings.Update(
                        for_you_scope=preset.for_you_scope, for_you_scope_set=True
                    ),
                )
        user_settings.record_search_preset(user.id, answer)
    return saved.after_change(user, row, None) if row is not None else None
