"""Search presets (core.search_presets): what each one sets, and applying one.

A first-run picker lists them with GET /search-presets and answers with
PUT /user/search-preset. Applying writes ordinary settings the person then
edits like any other: a filter holding the preset's prompt, and their
`for_you_scope`. "none" writes nothing but the answer, so a person who
starts from nothing is told apart from one who was never asked.
"""

from __future__ import annotations

import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db, user_settings
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.filtering.saved_filters import (
    FILTER_COLS,
    Filter,
    SavedFilter,
    after_filter_change,
    refuse_second_enabled,
)
from core import search_presets
from core.pay_screen import PayRecipe
from core.screening import Recipe
from core.tech_scope import ForYouScope

router = APIRouter()

Answer = Literal[search_presets.PresetKey, "none"]


class SearchPreset(BaseModel):
    """What applying the preset writes: a filter named `filter_name` holding
    `prompt`, and `for_you_scope` when it names one (null leaves the
    person's as it is). `title_screen` and `pay_screen` screen
    that filter while its prompt is unedited (they are keyed by
    `prompt_hash`); editing the prompt drops them."""

    key: search_presets.PresetKey
    name: str
    description: str
    filter_name: str
    prompt: str
    prompt_hash: str
    title_screen: Recipe | None
    pay_screen: PayRecipe | None
    for_you_scope: ForYouScope | None


class SearchPresetChoice(BaseModel):
    """The person's answer: a preset's key, or "none"."""

    preset: str
    chosen_at: datetime.datetime


class SearchPresets(BaseModel):
    """`choice` is null when the person has never answered."""

    presets: list[SearchPreset]
    choice: SearchPresetChoice | None


class SearchPresetPick(BaseModel):
    preset: Answer


class SearchPresetApplied(BaseModel):
    """What the answer wrote. `filter` is null for "none"."""

    choice: SearchPresetChoice
    filter: SavedFilter | None
    for_you_scope: ForYouScope | None


def _offer(preset: search_presets.SearchPreset) -> SearchPreset:
    return SearchPreset(
        key=preset.key,
        name=preset.name,
        description=preset.description,
        filter_name=preset.filter_name,
        prompt=preset.prompt,
        prompt_hash=preset.prompt_hash,
        title_screen=preset.title_screen,
        pay_screen=preset.pay_screen,
        for_you_scope=preset.for_you_scope,
    )


def _choice(user_id: int) -> SearchPresetChoice | None:
    choice = user_settings.search_preset_choice(user_id)
    return SearchPresetChoice(preset=choice.preset, chosen_at=choice.chosen_at) if choice else None


@router.get("/search-presets")
def list_search_presets(user: AuthedUser = Depends(require_user)) -> SearchPresets:
    return SearchPresets(
        presets=[_offer(p) for p in search_presets.PRESETS.values()],
        choice=_choice(user.id),
    )


@router.put("/user/search-preset")
def apply_search_preset(
    body: SearchPresetPick, user: AuthedUser = Depends(require_user)
) -> SearchPresetApplied:
    """Apply a preset, or record "none". A preset's filter is added enabled,
    so a person with a filter already on is refused with 409 ONE_FILTER
    naming it, and one with a filter of the preset's name with 409
    DUPLICATE_NAME; nothing is written either way."""
    preset = search_presets.PRESETS.get(body.preset)
    row: Filter | None = None
    with db.transaction():
        db.query_one("SELECT id FROM users WHERE id = %s FOR UPDATE", (user.id,))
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
            refuse_second_enabled(user.id)
            row = db.query_one_as(
                Filter,
                f"""
                INSERT INTO user_filters
                    (user_id, name, prompt, on_ambiguous, fail_closed, enabled, prompt_hash)
                VALUES (%s, %s, %s, %s, FALSE, TRUE, %s)
                RETURNING {FILTER_COLS}
                """,
                (
                    user.id,
                    preset.filter_name,
                    preset.prompt,
                    preset.on_ambiguous,
                    preset.prompt_hash,
                ),
            )
            assert row is not None
            # A preset that ranks nothing leaves what For you ranks as it is.
            if preset.for_you_scope is not None:
                user_settings.save(
                    user.id,
                    user_settings.Update(
                        for_you_scope=preset.for_you_scope, for_you_scope_set=True
                    ),
                )
        user_settings.record_search_preset(user.id, body.preset)
    choice = _choice(user.id)
    assert choice is not None
    return SearchPresetApplied(
        choice=choice,
        filter=after_filter_change(user, row, None) if row is not None else None,
        for_you_scope=user_settings.for_you_scope(user.id),
    )
