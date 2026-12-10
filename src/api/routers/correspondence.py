"""The mail router: every surface in `api.routers.mail`.

A person's mailbox, messages and conversations, the application pipeline
their mail derives, what it asks of them, and the administrator's inspection
and corrections. The debug routes register first; `openapi.json` is keyed in
registration order.
"""

from fastapi import APIRouter

from api.routers.mail import actions, debug, messages, pipeline

router = APIRouter()
router.include_router(debug.router)
router.include_router(pipeline.router)
router.include_router(messages.router)
router.include_router(actions.router)
