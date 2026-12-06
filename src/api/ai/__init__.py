"""One structured model call, and the settings that choose it.

The provider and model catalog projected from core.providers, the per-call
AIConfig a person's settings resolve to, validation of the parameters a person
may set, and parse(): one live request through the provider's declared wire,
parsed into a Pydantic model, with its call counted and its cost metered.
Batched calls go through core.batch; their results are stored by
api.ai.batch_results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
lazy from anthropic import AsyncAnthropic
lazy from anthropic.lib._parse._transform import transform_schema
lazy from openai import AsyncOpenAI

from core import providers, routing
from core.batch import cached_prompt, prompt_cache_key
from core.env import env_list
from core.fallback import exhaustion_reason
from core.providers.spec import Model, StructuredOutput

PROVIDERS = (*providers.PROVIDERS, "openai_compatible")

# The first model a provider declares is its default.
DEFAULT_MODELS: dict[str, str | None] = {
    name: p.models[0].name if p.models else None for name, p in providers.PROVIDERS.items()
} | {"openai_compatible": None}

# The server's own workhorse model. Separate from DEFAULT_MODELS because that
# map is legitimately nullable (openai_compatible has no default, the user
# supplies one), while the internal batch paths need a concrete model and
# should not each re-assert that this particular entry is not None.
DEFAULT_OPENAI_MODEL: str = providers.PROVIDERS["openai"].models[0].name

# Shown in the UI model picker; openai_compatible accepts any model string.
# Projected from the registry rather than maintained beside it: a second list
# of models is a second list to forget to update.
MODEL_CATALOG: dict[str, list[dict[str, str]]] = {
    name: [{"model": m.name, "note": m.note} for m in p.models if m.selectable]
    for name, p in providers.PROVIDERS.items()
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
    for provider in providers.PROVIDERS:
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
    declared = providers.model(model)
    if declared is not None:
        return declared.reasoning.accepts, declared.reasoning.rejects
    if model:
        # A named model this registry has never heard of: validate nothing and
        # let the provider answer. This is the case the rule exists for: a
        # model that shipped after the table was last read must not be blocked
        # by the table's ignorance.
        return (), ()
    known = providers.PROVIDERS.get(provider)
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
        declared = providers.model(model)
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
        known = providers.PROVIDERS.get(provider)
        supported = provider == "openai_compatible" or (
            known is not None and known.supports_temperature
        )
        if not supported:
            return "temperature is not supported for this provider"
        temperature = params["temperature"]
        if not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2:
            return "temperature must be between 0 and 2"
    return None


def _usage_counts(
    prompt: int,
    completion: int,
    total: int,
    cached: int = 0,
    cache_write: int | None = None,
    reasoning: int = 0,
) -> dict[str, int | None]:
    """The token counts every call records, with zero for a count the
    provider left out. cache_write stays None when the provider does not
    report it at all.

    Cached and reasoning tokens are SUBSETS of prompt and completion
    respectively, not additions: they are reported so spend can be attributed,
    never summed into the total."""
    return {
        "prompt_tokens": prompt or 0,
        "completion_tokens": completion or 0,
        "total_tokens": total or (prompt or 0) + (completion or 0),
        "cached_tokens": cached or 0,
        "cache_write_tokens": cache_write,
        "reasoning_tokens": reasoning or 0,
    }


def batch_usage(usage: dict | None) -> dict[str, int | None]:
    """The token counts of one batch result line, from its Responses-shaped
    usage object; empty when the line reported none."""
    if not usage:
        return {}
    details = usage.get("input_tokens_details") or {}
    return _usage_counts(
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        usage.get("total_tokens", 0),
        details.get("cached_tokens", 0),
        details.get("cache_write_tokens") if "cache_write_tokens" in details else None,
        (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0),
    )


def _detail(usage: Any, container: str, field: str) -> int:
    """Providers nest the cached/reasoning counts one level down and omit the
    container entirely when the count is zero."""
    return getattr(getattr(usage, container, None), field, 0) or 0


def _optional_detail(usage: Any, container: str, field: str) -> int | None:
    """Like _detail, but None when the provider does not report the field,
    so an absent count is not recorded as zero."""
    details = getattr(usage, container, None)
    if details is None or not hasattr(details, field):
        return None
    return getattr(details, field, None)


class PaidParseError(ValueError):
    """An unusable provider response whose reported usage must still be recorded."""

    def __init__(self, message: str, usage: dict[str, int | None]):
        super().__init__(message)
        self.usage = usage


async def parse[T: BaseModel](
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    timeout: float = 120.0,
) -> tuple[T | None, dict[str, int | None]]:
    """Send one structured request and return the parsed answer, or None when
    the model returned nothing usable, with the call's token counts.

    Raises AIPaused while AI is switched off, core.pricing.UnpricedModel
    before the request when its model has no price (none is counted as
    free), PaidParseError when a paid
    response cannot be parsed, and the provider's own error otherwise; a
    server-key error that says the account is out of credit also marks that
    provider exhausted for the fleet (api.model_fallback)."""
    import time as _time

    from api import ai_pause, budget, metrics
    from core import pricing

    # Every live paid request passes here (api.ai_pause), so this is also
    # where a call whose spend could not be counted is refused. One on the
    # instance's key is held to the weekly cap (api.budget.cap); a person's
    # own key is their bill.
    ai_pause.check()
    pricing.require_price(cfg.model)
    if cfg.key_source != "byo":
        budget.check_spend_cap(live=True)
    start = _time.monotonic()
    try:
        result = await _parse(cfg, instructions, input_text, response_model, timeout)
    except Exception as exc:
        message = str(exc).lower()
        outcome = "rate_limited" if ("429" in message or "rate limit" in message) else "error"
        reason = exhaustion_reason(cfg.provider, exc) if cfg.key_source == "owner" else None
        if reason:
            # The server's account, so every worker should know. A person's
            # own key running dry says nothing about the fleet's.
            from api import model_fallback

            outcome = "exhausted"
            model_fallback.mark(cfg.provider, reason, model=cfg.model, purpose=None)
        metrics.AI_CALLS.labels(cfg.provider, cfg.model, outcome).inc()
        raise
    metrics.AI_CALLS.labels(cfg.provider, cfg.model, "ok").inc()
    metrics.AI_CALL_DURATION.labels(cfg.provider).observe(_time.monotonic() - start)
    _, usage = result
    if usage:
        cost = pricing.estimate_cost_usd(
            cfg.model,
            usage["prompt_tokens"],
            usage["completion_tokens"],
            cached_tokens=usage.get("cached_tokens"),
            cache_write_tokens=usage.get("cache_write_tokens"),
        )
        if cost is not None:
            metrics.AI_COST_USD.labels(cfg.provider, cfg.model, cfg.key_source).inc(float(cost))
    return result


def _chat_usage(usage: Any) -> dict[str, int | None]:
    """Chat Completions usage, billed as reported: prompt plus completion.

    Gemini's compatible endpoint fills the same fields. Whether its
    completion_tokens includes thinking is not documented (compatibility page,
    read 2026-11-28); reasoning_tokens, when present, is read as a subset of
    completion as for every other provider, never added to it.
    """
    return _usage_counts(
        getattr(usage, "prompt_tokens", 0) or 0,
        getattr(usage, "completion_tokens", 0) or 0,
        getattr(usage, "total_tokens", 0) or 0,
        cached=_detail(usage, "prompt_tokens_details", "cached_tokens"),
        cache_write=_optional_detail(usage, "prompt_tokens_details", "cache_write_tokens"),
        reasoning=_detail(usage, "completion_tokens_details", "reasoning_tokens"),
    )


async def _parse_json_object[T: BaseModel](
    client: AsyncOpenAI,
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    declared: Model,
    timeout: float,
) -> tuple[T | None, dict[str, int | None]]:
    """Parse JSON from models that do not enforce a response schema.

    The model's declared output mode selects this path. Include the literal
    word "json" when required; DeepSeek otherwise rejects the request.
    Apply its declared reasoning default: leaving effort unset costs 79 more
    input tokens per request than "low".

    Validate the parsed object against the requested model. Reject truncated
    responses as token-budget failures before parsing their incomplete JSON.
    """
    spec = declared.structured_output
    if spec.requires_literal_json_in_prompt and "json" not in instructions.lower():
        instructions = f"{instructions}\n\nReturn a single json object."

    kwargs: dict[str, Any] = {}
    if "temperature" in cfg.params:
        kwargs["temperature"] = cfg.params["temperature"]
    kwargs["max_tokens"] = cfg.params.get(
        "max_output_tokens", declared.output.default_max_output_tokens
    )
    effort_param = declared.reasoning.param
    if effort_param:
        effort = cfg.params.get(effort_param, declared.reasoning.default)
        if effort:
            kwargs[effort_param] = effort

    completion = await client.chat.completions.create(
        model=cfg.model,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": input_text},
        ],
        response_format={"type": "json_object"},
        timeout=timeout,
        **kwargs,
    )
    usage = _chat_usage(completion.usage)
    choice = completion.choices[0] if completion.choices else None
    if choice is None:
        return None, usage
    truncated = declared.output.truncation_finish_reason
    if truncated is not None and choice.finish_reason == truncated:
        raise PaidParseError(
            f"{cfg.model} stopped at the output limit "
            f"({kwargs['max_tokens']} tokens); the response is incomplete",
            usage,
        )
    content = choice.message.content
    if not content:
        return None, usage
    try:
        return response_model.model_validate_json(content), usage
    except ValueError as exc:
        raise PaidParseError(str(exc), usage) from exc


async def _parse_anthropic[T: BaseModel](
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    timeout: float,
) -> tuple[T | None, dict[str, int | None]]:
    client = AsyncAnthropic(api_key=cfg.api_key, timeout=timeout)
    # The schema the Messages API enforces, as the batch transport sends it.
    # messages.create rather than messages.parse: parse validates inside the
    # SDK, so a reply cut at max_tokens raised a bare ValidationError that
    # dropped the usage of a paid call and answered 500 (a 90-field Dayforce
    # form, 2026-11-29).
    output_config: Any = {
        "format": {"type": "json_schema", "schema": transform_schema(response_model)}
    }
    if cfg.params.get("effort"):
        output_config["effort"] = cfg.params["effort"]
    max_tokens = cfg.params.get("max_output_tokens", 4000)
    response = await client.messages.create(
        model=cfg.model,
        max_tokens=max_tokens,
        system=instructions,
        messages=[{"role": "user", "content": input_text}],
        output_config=output_config,
    )
    cached = getattr(response.usage, "cache_read_input_tokens", 0) or 0
    writes = getattr(response.usage, "cache_creation_input_tokens", 0) or 0
    usage = _usage_counts(
        (getattr(response.usage, "input_tokens", 0) or 0) + cached + writes,
        getattr(response.usage, "output_tokens", 0),
        0,
        cached=cached,
        cache_write=writes,
    )
    if response.stop_reason == "max_tokens":
        raise PaidParseError(
            f"{cfg.model} stopped at the output limit ({max_tokens} tokens); "
            "the response is incomplete",
            usage,
        )
    text = "".join(getattr(b, "text", "") for b in response.content if b.type == "text")
    if not text:
        return None, usage
    try:
        return response_model.model_validate_json(text), usage
    except ValueError as exc:
        raise PaidParseError(str(exc), usage) from exc


def _openai_client(cfg: AIConfig, declared: providers.Provider | None) -> AsyncOpenAI:
    """A client for any OpenAI-protocol provider, pointed at its endpoint."""
    client_kwargs: dict[str, Any] = {"api_key": cfg.api_key}
    if declared is not None and declared.base_url:
        # A declared provider's endpoint is our own constant, so it does not
        # need the SSRF-pinned transport below, which exists because
        # openai_compatible takes a base_url from the user.
        client_kwargs["base_url"] = declared.base_url
    elif cfg.provider == "openai_compatible" and cfg.base_url:
        from api.ssrf import safe_async_client

        client_kwargs["base_url"] = cfg.base_url
        client_kwargs["http_client"] = safe_async_client()
    return AsyncOpenAI(**client_kwargs)


async def _parse_openai_responses[T: BaseModel](
    client: AsyncOpenAI,
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    timeout: float,
) -> tuple[T | None, dict[str, int | None]]:
    response = await client.responses.parse(
        model=cfg.model,
        **cached_prompt(cfg.model, instructions, input_text),
        text_format=response_model,
        reasoning={"effort": cfg.params.get("reasoning_effort", "low")},
        # Covers reasoning AND output on the Responses API; too small and
        # the JSON gets truncated mid-string after a long reasoning pass.
        max_output_tokens=cfg.params.get("max_output_tokens", 6000),
        store=False,
        # Same key the batched path uses for these instructions, so a
        # live check and the sweep share one prompt cache.
        prompt_cache_key=prompt_cache_key(instructions),
        timeout=timeout,
    )
    reported = response.usage
    usage = _usage_counts(
        getattr(reported, "input_tokens", 0) or 0,
        getattr(reported, "output_tokens", 0) or 0,
        getattr(reported, "total_tokens", 0) or 0,
        cached=_detail(reported, "input_tokens_details", "cached_tokens"),
        cache_write=_optional_detail(reported, "input_tokens_details", "cache_write_tokens"),
        reasoning=_detail(reported, "output_tokens_details", "reasoning_tokens"),
    )
    return response.output_parsed, usage


async def _parse_chat_completions[T: BaseModel](
    client: AsyncOpenAI,
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    timeout: float,
) -> tuple[T | None, dict[str, int | None]]:
    # Every chat-wire provider that enforces a schema lands here: xAI, Gemini
    # and any user-configured openai_compatible endpoint. Each accepts a strict
    # json_schema response_format, which is what .parse() sends. DeepSeek
    # accepts only json_object and takes _parse_json_object instead.
    completion_kwargs: dict[str, Any] = {}
    if "temperature" in cfg.params:
        completion_kwargs["temperature"] = cfg.params["temperature"]
    if "max_output_tokens" in cfg.params:
        completion_kwargs["max_tokens"] = cfg.params["max_output_tokens"]
    # The declared reasoning value is sent as _parse_json_object sends it, so a
    # model runs at the effort the caller chose or the datasheet's default
    # rather than the vendor's own (gemini-4-neon's is "high"). A model with no
    # parameter, or no published value, sends nothing.
    declared = providers.model(cfg.model)
    effort_param = declared.reasoning.param if declared is not None else None
    if declared is not None and effort_param and declared.reasoning.accepts:
        effort = cfg.params.get(effort_param, declared.reasoning.default)
        if effort:
            completion_kwargs[effort_param] = effort
    completion = await client.chat.completions.parse(
        model=cfg.model,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": input_text},
        ],
        response_format=response_model,
        timeout=timeout,
        **completion_kwargs,
    )
    usage = _chat_usage(completion.usage)
    parsed = completion.choices[0].message.parsed if completion.choices else None
    return parsed, usage


async def _parse[T: BaseModel](
    cfg: AIConfig,
    instructions: str,
    input_text: str,
    response_model: type[T],
    timeout: float = 120.0,
) -> tuple[T | None, dict[str, int | None]]:
    """Dispatch to the request shape the provider's wire and the model's
    declared output mode call for."""
    declared = providers.PROVIDERS.get(cfg.provider)
    if declared is not None and declared.wire is providers.Wire.ANTHROPIC_MESSAGES:
        return await _parse_anthropic(cfg, instructions, input_text, response_model, timeout)

    client = _openai_client(cfg, declared)
    if declared is not None and declared.wire is providers.Wire.OPENAI_RESPONSES:
        return await _parse_openai_responses(
            client, cfg, instructions, input_text, response_model, timeout
        )

    # Among the chat-wire providers, the DECLARED MODE decides whether the
    # provider can be asked to enforce a schema. Wire chose the protocol above;
    # this chooses what to ask for within it. Dispatching on the declaration
    # rather than on the provider name is what stops the next json_object
    # provider needing a branch of its own.
    declared_model = providers.model(cfg.model)
    if (
        declared_model is not None
        and declared_model.structured_output.mode is StructuredOutput.JSON_OBJECT
    ):
        return await _parse_json_object(
            client, cfg, instructions, input_text, response_model, declared_model, timeout
        )
    return await _parse_chat_completions(
        client, cfg, instructions, input_text, response_model, timeout
    )
