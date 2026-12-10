"""The title and pay screens in force, by exact prompt hash.

The search presets' own screens (core.search_presets) with the instance's
`title_screens` and `pay_screens` laid over them, so an administrator's entry
for a hash wins, and a null entry turns a preset's screen off without a
deploy. Every reader of a screen reads it here.
"""

from __future__ import annotations

from api.config import legacy_get_config
from core import search_presets
from core.pay_screen import PayRecipe
from core.screening import Recipe


def title() -> dict[str, Recipe]:
    merged = {**search_presets.TITLE_SCREENS, **legacy_get_config("title_screens")}
    return {h: recipe for h, recipe in merged.items() if recipe is not None}


def pay() -> dict[str, PayRecipe]:
    merged = {**search_presets.PAY_SCREENS, **legacy_get_config("pay_screens")}
    return {h: recipe for h, recipe in merged.items() if recipe is not None}
