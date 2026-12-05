"""The title and pay screens in force, by exact prompt hash.

The search presets' own screens (core.search_presets) with the instance's
`title_screens` and `pay_screens` laid over them, so an administrator's entry
for a hash wins. Every reader of a screen reads it here.
"""

from __future__ import annotations

from api import db
from core import search_presets
from core.pay_screen import PayRecipe
from core.screening import Recipe


def title() -> dict[str, Recipe]:
    return {**search_presets.TITLE_SCREENS, **db.get_config("title_screens")}


def pay() -> dict[str, PayRecipe]:
    return {**search_presets.PAY_SCREENS, **db.get_config("pay_screens")}
