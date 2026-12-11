"""What a model call may use, and the config one is chosen as.

The provider and model catalog projected from core.providers, the defaults,
the models the server's own keys may run, validation of the parameters a
person may set, and AIConfig: the one call's provider, key, model and
parameters that api.budget resolves a person's settings to and api.ai sends.
Below both, so the budget can choose a call without importing the code that
makes it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core import routing
from core.env import env_list
from core.providers import registry

PROVIDERS = (*registry.PROVIDERS, "openai_compatible")

# The first model a provider declares is its default.
DEFAULT_MODELS: dict[str, str | None] = {
    name: p.models[0].name if p.models else None for name, p in registry.PROVIDERS.items()
} | {"openai_compatible": None}

# The server's own workhorse model. Separate from DEFAULT_MODELS because that
# map is legitimately nullable (openai_compatible has no default, the user
# supplies one), while the internal batch paths need a concrete model and
# should not each re-assert that this particular entry is not None.
DEFAULT_OPENAI_MODEL: str = registry.PROVIDERS["openai"].models[0].name

# Shown in the UI model picker; openai_compatible accepts any model string.
# Projected from the registry rather than maintained beside it: a second list
# of models is a second list to forget to update.
MODEL_CATALOG: dict[str, list[dict[str, str]]] = {
    name: [{"model": m.name, "note": m.note} for m in p.models if m.selectable]
    for name, p in registry.PROVIDERS.items()
} | {"openai_compatible": []}

# gpt-6-luna is in the default because the system's own tasks run on it
# (core/shapes.py), and a managed board bootstrapped on it refuses its own
# runs with MODEL_NOT_ALLOWED when a budgeted sponsor's allowlist omits it.
OWNER_KEY_MODELS = set(env_list("JOBTRACKER_OWNER_KEY_MODELS", "gpt-5-nano,gpt-5-mini,gpt-6-luna"))


def owner_models(unlimited: bool) -> list[str]:
    """Models usable on the server's keys, sorted: everything for unlimited
    users, the allowlist for budgeted ones, from each provider with a key
    configured."""
    usable = []
    for provider in registry.PROVIDERS:
        if not routing.server_key(provider):
            continue
        for entry in MODEL_CATALOG[provider]:
            if unlimited or entry["model"] in OWNER_KEY_MODELS:
                usable.append(entry["model"])
    return sorted(usable)


def _declared_efforts(provider: str, model: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return a model's declared reasoning efforts, or the provider's union.

    Unknown models bypass local validation. Rejecting a supported model would
    block working requests; the provider can reject an unsupported effort.

    Without a model name, derive the accepted efforts from the provider's
    model declarations. Keep one source of truth for incompatible models.
    """
    declared = registry.model(model)
    if declared is not None:
        return declared.reasoning.accepts, declared.reasoning.rejects
    if model:
        # A named model this registry has never heard of: validate nothing and
        # let the provider answer. This is the case the rule exists for: a
        # model that shipped after the table was last read must not be blocked
        # by the table's ignorance.
        return (), ()
    known = registry.PROVIDERS.get(provider)
    if known is None:
        return (), ()
    accepts: set[str] = set()
    for m in known.models:
        accepts.update(m.reasoning.accepts)
    return tuple(sorted(accepts)), ()


@dataclass
class AIConfig:
    """Everything one model call needs: who serves it, with whose key, which
    model and parameters, and what was substituted on the way."""

    provider: str
    api_key: str
    key_source: str
    model: str
    base_url: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    # WHAT THE USER ASKED FOR, when it is not what they are getting.
    #
    # An owner-credit user whose stored ai_model is outside their allowlist has
    # it replaced at call time. The setting saves, renders back on Preferences,
    # and does not describe the model that runs - a stored value and an
    # effective value that disagree with nothing saying so.
    #
    # None when the two agree, so `substituted_from` being set IS the fact that
    # a substitution happened; there is no separate flag to fall out of step
    # with it.
    substituted_from: str | None = None
    substitution_reason: str | None = None
    # The model this config ran instead of, because that model's provider was
    # out of credit (api.model_fallback). Kept apart from substituted_from,
    # which is the allowlist's substitution of what the person asked for.
    fallback_from: str | None = None


def validate_params(provider: str, params: dict[str, Any], model: str | None = None) -> str | None:
    """The reason `params` cannot be used with this provider, or None.

    `model` is optional because the settings route does not always know it. When
    it is given and declared, the reasoning value is checked against that
    model's own accepted set; otherwise against the provider's union.
    """
    allowed = {"reasoning_effort", "effort", "max_output_tokens", "temperature"}
    unknown = set(params) - allowed
    if unknown:
        return f"unknown params: {sorted(unknown)}"
    accepts, rejects = _declared_efforts(provider, model)
    for key in ("reasoning_effort", "effort"):
        if key not in params:
            continue
        declared = registry.model(model)
        if declared is not None and declared.reasoning.param is None:
            return f"{model} does not support an effort parameter"
        value = params[key]
        if value in rejects:
            return f"{model or provider} rejects {key}={value!r}"
        if accepts and value not in accepts:
            return f"{key} must be one of {accepts}"
    if "max_output_tokens" in params:
        max_output = params["max_output_tokens"]
        if not isinstance(max_output, int) or not 256 <= max_output <= 64000:
            return "max_output_tokens must be an integer between 256 and 64000"
    if "temperature" in params:
        known = registry.PROVIDERS.get(provider)
        supported = provider == "openai_compatible" or (
            known is not None and known.supports_temperature
        )
        if not supported:
            return "temperature is not supported for this provider"
        temperature = params["temperature"]
        if not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2:
            return "temperature must be between 0 and 2"
    return None
