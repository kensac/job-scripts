"""The gate a route passes before it makes a model call for a person."""

from api import ai_pause
from api.budget import cap, entitlements
from api.identity import AuthedUser
from api.model_choice import AIConfig
from api.problem import refuse

PAUSED_MESSAGE = "AI features are paused by an administrator. Everything else still works."
SPEND_CAP_REACHED = "SPEND_CAP_REACHED"
CAP_MESSAGE = (
    "This site's weekly AI spending cap is reached. AI features on the shared key come back "
    "when the week rolls over (Monday, UTC), or with your own API key now."
)


def require_config(user: AuthedUser) -> AIConfig:
    """The model config this person's calls run on, or a refusal: 503 while
    AI is paused, 402 when their budget or key gives them no access or the
    instance's weekly spend cap is reached."""
    # Before the budget, so a paused site says so instead of naming a key.
    if ai_pause.paused():
        raise refuse(503, "AI_PAUSED", PAUSED_MESSAGE)
    try:
        cfg = entitlements.resolve_ai_config(user.id, entitlements.get_entitlement(user))
    except entitlements.AIAccessError as exc:
        raise refuse(402, exc.reason, exc.message) from exc
    if cfg.key_source != "byo":
        try:
            cap.check_spend_cap(live=True)
        except cap.SpendCapReached as exc:
            raise refuse(402, SPEND_CAP_REACHED, CAP_MESSAGE) from exc
    return cfg
