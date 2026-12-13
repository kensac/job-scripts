"""The shared preset library (api.filters.presets)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import db
from api.filters import presets
from api.filters.presets import PRESET_COLS, FilterPreset, PresetBody
from api.identity import AuthedUser
from api.models import Ok
from api.routers.admin.shared import require_admin

router = APIRouter()


class FilterPresets(BaseModel):
    presets: list[FilterPreset]


@router.get("/filter-presets")
def admin_list_presets(user: AuthedUser = Depends(require_admin)) -> FilterPresets:
    return FilterPresets(
        presets=db.query_as(FilterPreset, f"SELECT {PRESET_COLS} FROM filter_presets ORDER BY name")
    )


@router.post("/filter-presets")
def create_preset(body: PresetBody, user: AuthedUser = Depends(require_admin)) -> FilterPreset:
    return presets.create(body)


@router.patch("/filter-presets/{preset_id}")
def patch_preset(
    preset_id: int, body: PresetBody, user: AuthedUser = Depends(require_admin)
) -> FilterPreset:
    return presets.update(preset_id, body)


@router.delete("/filter-presets/{preset_id}")
def delete_preset(preset_id: int, user: AuthedUser = Depends(require_admin)) -> Ok:
    presets.delete(preset_id)
    return Ok()
