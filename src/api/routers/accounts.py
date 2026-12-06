"""Sign-in routes under /v1/auth, assembled from their domains."""

from fastapi import APIRouter

from api.routers.auth_routes import password, providers, session, tokens

router = APIRouter()
router.include_router(providers.router)
router.include_router(password.router)
router.include_router(session.router)
router.include_router(tokens.router)
