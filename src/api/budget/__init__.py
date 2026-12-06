"""Who may spend on AI, and where spend is counted.

This module resolves a person's entitlement and model config. The weekly
dollar cap lives in `api.budget.cap`, and the ledger writes in
`api.budget.booking`; both are re-exported here, so callers import `api.budget`.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from api import crypto, db, user_settings
from api.budget import reservations
from api.budget.booking import (
    Booking,
    book_live,
    record_managed_board_tokens,
    record_parse_failures,
    record_tokens,
)
from api.budget.cap import (
    SpendCapReached,
    check_spend_cap,
    instance_spend_this_week,
    spend_cap_status,
)
from core import pricing, providers, routing
lazy from api.auth import AuthedUser

if TYPE_CHECKING:
    from api import ai
    from api.user_settings import Credentials

__all__ = [
    "BUDGET_EXCEEDED",
    "DEFAULT_BUDGET_KEY",
    "AIAccessError",
    "AIBudgetExceeded",
    "AIConfigUnavailable",
    "AccessReason",
    "Booking",
    "Entitlement",
    "SpendCapReached",
    "access_failure",
    "access_message",
    "book_live",
    "by_default",
    "check_spend_cap",
    "get_entitlement",
    "instance_spend_this_week",
    "load_config",
    "owner_allowed_models",
    "owner_budget",
    "record_managed_board_tokens",
    "record_parse_failures",
    "record_tokens",
    "resolve_ai_config",
    "spend_cap_status",
    "spent_this_week",
]


@dataclass
class Entitlement:
    """What a person may spend: the shared (owner) key and its weekly token
    cap through their groups, and whether they brought their own key."""

    owner_key: bool
    weekly_token_budget: int | None
    spent_this_week: int
    has_byo_key: bool
    groups: list[str]

    @property
    def budget_exhausted(self) -> bool:
        return (
            self.weekly_token_budget is not None
            and self.spent_this_week >= self.weekly_token_budget
        )

    @property
    def key_source(self) -> str | None:
        if self.has_byo_key:
            return "byo"
        if self.owner_key and not self.budget_exhausted:
            return "owner"
        return None


AccessReason = Literal["NO_API_KEY", "NO_MODEL", "NO_PRICE", "BUDGET_EXCEEDED"]
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


class AIAccessError(Exception):
    def __init__(self, reason: AccessReason, entitlement: Entitlement, model: str | None = None):
        super().__init__(reason)
        self.reason: AccessReason = reason
        self.entitlement = entitlement
        # The model a NO_PRICE refusal is about.
        self.model = model

    @property
    def message(self) -> str:
        return access_message(self.reason, self.entitlement, self.model)


class AIConfigUnavailable(AIAccessError, LookupError):
    pass


class AIBudgetExceeded(AIAccessError, PermissionError):
    pass


def access_message(reason: AccessReason, entitlement: Entitlement, model: str | None = None) -> str:
    """The sentence a person is shown for an access refusal."""
    if reason == "NO_MODEL":
        return "Choose a model for your provider under AI & keys."
    if reason == "NO_PRICE":
        return pricing.unpriced_message(model or "")
    if reason == "NO_API_KEY":
        return "There is no available key to run on. Add your own API key under AI & keys."
    cap = entitlement.weekly_token_budget or 0
    return (
        f"The shared weekly AI budget is used up: {entitlement.spent_this_week:,} of {cap:,} tokens "
        "counted over the last seven days. Tokens free up as older use passes seven days. "
        "To keep going now, add your own API key under AI & keys; your own key has no cap "
        "and is billed to you."
    )


def access_failure(user: AuthedUser) -> AIAccessError | None:
    """Why this person cannot run AI work now, or None when they can."""
    try:
        resolve_ai_config(user.id, get_entitlement(user))
    except AIAccessError as exc:
        return exc
    return None


DEFAULT_BUDGET_KEY = "default_weekly_token_budget"


def _group_grants(groups: list[str]) -> list[dict]:
    """The group_budgets rows these groups hold."""
    if not groups:
        return []
    return db.query(
        "SELECT weekly_token_budget, allowed_models FROM group_budgets WHERE group_name = ANY(%s)",
        (groups,),
    )


def _default_grant() -> list[dict]:
    """The instance default (`default_weekly_token_budget`) as one capped
    grant on the default model policy, or none when it is zero."""
    default = int(db.get_config(DEFAULT_BUDGET_KEY) or 0)
    return [{"weekly_token_budget": default, "allowed_models": None}] if default > 0 else []


def _grants(groups: list[str]) -> list[dict]:
    """What gives these groups the shared key: their group budgets, or, when
    no group of theirs has one, the instance default. A person in no
    budgeted group on an instance whose default is zero needs their own key."""
    return _group_grants(groups) or _default_grant()


# `_grants` plus a person's own key, over a `users` row in SQL, for the
# queries that pick whose work to run: verification and pay demand, and the
# scheduled filter runs. One rendering, so a person the default budget lets in
# is not left out of them. Binds %(default_weekly_token_budget)s
# (`entitled_params`).
_BUDGETED = "ARRAY(SELECT group_name FROM group_budgets)::text[]"


def entitled_sql(user: str) -> str:
    """Whether the `users` row aliased `user` may run AI work: their own key,
    a budgeted group, or, in no budgeted group, a nonzero instance default."""
    return (
        f"({user_settings.has_own_key_sql(f'{user}.id')}"
        f" OR {user}.groups && {_BUDGETED}"
        f" OR %(default_weekly_token_budget)s > 0)"
    )


def entitled_params() -> dict[str, int]:
    """The parameters `entitled_sql` binds."""
    return {"default_weekly_token_budget": int(db.get_config(DEFAULT_BUDGET_KEY) or 0)}


def by_default(groups: list[str]) -> bool:
    """Whether these groups reach the shared key only through the instance
    default rather than a group budget."""
    return not _group_grants(groups) and bool(_default_grant())


def owner_budget(groups: list[str]) -> tuple[bool, int | None]:
    """Whether these groups have server credits and their shared weekly cap."""
    grants = _grants(groups)
    if not grants:
        return False, None
    budgets = [g["weekly_token_budget"] for g in grants]
    if any(b is None for b in budgets):
        return True, None
    return True, max(budgets)


def spent_this_week(user_id: int) -> int:
    """Tokens this person ran on the owner key over the last seven days, and
    the tokens their batches still running hold (api.budget.reservations):
    those are billed already and reach the ledger only when collected."""
    row = db.query_one(
        "SELECT (SELECT COALESCE(SUM(total_tokens), 0) FROM model_calls "
        "WHERE user_id = %(user_id)s AND key_source = 'owner' "
        "AND created_at >= now() - interval '7 days') "
        f"+ {reservations.person_reserved_sql('user_id')} AS spent",
        {"user_id": user_id},
    )
    return int(row["spent"]) if row else 0


def get_entitlement(user: AuthedUser) -> Entitlement:
    owner, weekly = owner_budget(user.groups)
    return Entitlement(
        owner_key=owner,
        weekly_token_budget=weekly,
        spent_this_week=spent_this_week(user.id) if owner else 0,
        has_byo_key=user_settings.has_own_key(user.id),
        groups=list(user.groups),
    )


def owner_allowed_models(groups: list[str]) -> list[str]:
    """Models this user may run on the owner key: union across their tiers.
    A tier with an explicit allowed_models list grants exactly those; a NULL
    tier grants the default policy for its budget class. Everything is
    intersected with what the server actually has keys for."""
    from api import ai

    rows = _grants(groups)
    allowed: set[str] = set()
    for r in rows:
        if r["allowed_models"] is not None:
            allowed |= set(r["allowed_models"])
        else:
            allowed |= set(ai.owner_models(r["weekly_token_budget"] is None))
    keyed = {
        m["model"]
        for provider, models in ai.MODEL_CATALOG.items()
        if routing.server_key(provider)
        for m in models
    }
    return sorted(allowed & keyed)


def resolve_ai_config(user_id: int, entitlement: Entitlement) -> ai.AIConfig:
    """Resolve the effective model and credentials or a typed access refusal.

    A person's own key wins whenever they have one stored; otherwise the
    owner key, within their groups' cap and allowed models."""
    creds = user_settings.credentials(user_id)
    if entitlement.has_byo_key and creds.api_key_enc:
        config = _own_key_config(creds, creds.api_key_enc, entitlement)
    elif not entitlement.owner_key:
        raise AIConfigUnavailable("NO_API_KEY", entitlement)
    elif entitlement.budget_exhausted:
        raise AIBudgetExceeded(BUDGET_EXCEEDED, entitlement)
    else:
        config = _owner_key_config(creds, entitlement)
    # Said here, where the person's settings page and every route gate read
    # it, rather than only when the call is refused (api.ai.parse): a model
    # on their own key that no datasheet or administrator prices would run
    # uncounted.
    if pricing.rates_for(config.model) is None:
        raise AIConfigUnavailable("NO_PRICE", entitlement, config.model)
    return config


def _own_key_config(
    creds: Credentials, api_key_enc: bytes, entitlement: Entitlement
) -> ai.AIConfig:
    """The person's own key, with their chosen model or the provider default."""
    from api import ai

    provider = creds.ai_provider
    model = creds.ai_model or ai.DEFAULT_MODELS.get(provider)
    if not model:
        raise AIConfigUnavailable("NO_MODEL", entitlement)
    return ai.AIConfig(
        provider=provider,
        api_key=crypto.decrypt(api_key_enc),
        key_source="byo",
        model=model,
        base_url=creds.ai_base_url,
        params=creds.ai_params,
    )


def _owner_key_config(creds: Credentials, entitlement: Entitlement) -> ai.AIConfig:
    """The owner key, on the person's chosen model when their groups allow it
    and otherwise on an allowed substitute, reported as a substitution."""
    from api import ai

    allowed = owner_allowed_models(entitlement.groups)
    chosen = creds.ai_model
    model = chosen
    substituted_from = reason = None
    if model not in allowed:
        model = (
            ai.DEFAULT_MODELS["openai"]
            if ai.DEFAULT_MODELS["openai"] in allowed
            else (allowed[0] if allowed else None)
        )
        # Only a real substitution is reported. A user who never chose a
        # model has not had one taken away, and saying so would put a
        # correction on a screen where nothing was corrected.
        if chosen:
            substituted_from = chosen
            reason = (
                f"{chosen} is not available on shared credits; "
                f"{model} was used instead. Add your own API key to choose freely."
            )
    if not model:
        raise AIConfigUnavailable("NO_API_KEY", entitlement)
    provider = providers.provider_of(model) or "openai"
    return ai.AIConfig(
        provider=provider,
        api_key=routing.server_key(provider),
        key_source="owner",
        model=model,
        params={k: v for k, v in creds.ai_params.items() if k != "temperature"},
        substituted_from=substituted_from,
        substitution_reason=reason,
    )


def load_config(user_id: int, ignore_budget: bool = False) -> tuple[Entitlement, ai.AIConfig]:
    """The person's entitlement and model config for a task. With
    ignore_budget the shared weekly cap is lifted for this task only (a
    hand-written task row, or a managed board's sponsor): the spend is still
    recorded, the cap itself does not move (the maintainer, 2026-09-08:
    raising it and putting it back for one run was the wrong tool)."""
    user = db.query_one("SELECT id, sub, email, name, groups FROM users WHERE id = %s", (user_id,))
    if not user:
        raise LookupError("unknown user")
    authed = AuthedUser(
        id=user["id"],
        sub=user["sub"],
        email=user["email"] or "",
        name=user["name"] or "",
        groups=user["groups"] or [],
    )
    entitlement = get_entitlement(authed)
    if ignore_budget and entitlement.owner_key:
        entitlement = dataclasses.replace(entitlement, weekly_token_budget=None)
    return entitlement, resolve_ai_config(user_id, entitlement)
