"""The gate a route passes before it makes a model call for a person."""

from api import ai_pause, budget
from api.ai import AIConfig
from api.problem import refuse
lazy from api.auth import AuthedUser

PAUSED_MESSAGE = "AI features are paused by an administrator. Everything else still works."


def require_config(user: AuthedUser) -> AIConfig:
    """The model config this person's calls run on, or a refusal: 503 while
    AI is paused, 402 when their budget or key gives them no access."""
    # Before the budget, so a paused site says so instead of naming a key.
    if ai_pause.paused():
        raise refuse(503, "AI_PAUSED", PAUSED_MESSAGE)
    try:
        return budget.resolve_ai_config(user.id, budget.get_entitlement(user))
    except budget.AIAccessError as exc:
        raise refuse(402, exc.reason, exc.message) from exc
