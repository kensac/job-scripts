"""Sign-in routes under /v1/auth, assembled from their domains."""

from fastapi import APIRouter

from api.routers.auth_routes import session

router = APIRouter()
router.include_router(session.router)
