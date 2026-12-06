"""Sign-in routes under /v1/auth, assembled from their domains."""

from fastapi import APIRouter

from api.routers.auth_routes import account, identities, oidc, password, providers, session, tokens

router = APIRouter()
router.include_router(providers.router)
router.include_router(password.router)
router.include_router(oidc.router)
router.include_router(identities.router)
router.include_router(session.router)
router.include_router(tokens.router)
router.include_router(account.router)
