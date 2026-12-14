"""Admin source catalog routes, grouped by read and write responsibility."""

from fastapi import APIRouter

from api.routers.source_management import (
    bulk_import,
    bulk_switch,
    catalog,
    listing,
    starter_catalog,
    title_screening,
)

router = APIRouter(prefix="/admin")
router.include_router(listing.router)
# Ahead of catalog, whose /sources/{name} would otherwise take its path.
router.include_router(starter_catalog.router)
router.include_router(catalog.router)
router.include_router(bulk_switch.router)
router.include_router(bulk_import.router)
router.include_router(title_screening.router)
