"""One structured model call.

parse(): one live request through the provider's declared wire, parsed into
a Pydantic model, with its call counted and its cost metered. What a call may
use, and the AIConfig it runs on, are api.model_choice's; the usage shape it
returns is api.model_calls'. Batched calls go through core.batch; their
results are stored by api.ai.batch_results.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel
lazy from anthropic import AsyncAnthropic
lazy from anthropic.lib._parse._transform import transform_schema
lazy from openai import AsyncOpenAI, ContentFilterFinishReasonError, LengthFinishReasonError

from api import ai_pause, metrics, model_fallback
from api.budget import cap
from api.model_calls import PaidParseError, usage_counts
from api.model_choice import AIConfig
from api.ssrf import safe_async_client
from core import pricing
from core.batch.specs import cached_prompt, prompt_cache_key
from core.fallback import exhaustion_reason
from core.providers import registry
from core.providers.spec import Model, Provider, StructuredOutput, Wire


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
    # Every live paid request passes here (api.ai_pause), so this is also
    # where a call whose spend could not be counted is refused. One on the
    # instance's key is held to the weekly cap (api.budget.cap); a person's
    # own key is their bill.
    ai_pause.check()
    pricing.require_price(cfg.model)
    if cfg.key_source != "byo":
        cap.check_spend_cap(live=True)
    start = time.monotonic()
    try:
        result = await _parse(cfg, instructions, input_text, response_model, timeout)
    except Exception as exc:
        message = str(exc).lower()
        outcome = "rate_limited" if ("429" in message or "rate limit" in message) else "error"
        reason = exhaustion_reason(cfg.provider, exc) if cfg.key_source == "owner" else None
        if reason:
            # The server's account, so every worker should know. A person's
            # own key running dry says nothing about the fleet's.
            outcome = "exhausted"
            model_fallback.mark(cfg.provider, reason, model=cfg.model, purpose=None)
        metrics.AI_CALLS.labels(cfg.provider, cfg.model, outcome).inc()
        raise
    metrics.AI_CALLS.labels(cfg.provider, cfg.model, "ok").inc()
    metrics.AI_CALL_DURATION.labels(cfg.provider).observe(time.monotonic() - start)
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
    return usage_counts(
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
    usage = usage_counts(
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


def _openai_client(cfg: AIConfig, declared: Provider | None) -> AsyncOpenAI:
    """A client for any OpenAI-protocol provider, pointed at its endpoint."""
    client_kwargs: dict[str, Any] = {"api_key": cfg.api_key}
    if declared is not None and declared.base_url:
        # A declared provider's endpoint is our own constant, so it does not
        # need the SSRF-pinned transport below, which exists because
        # openai_compatible takes a base_url from the user.
        client_kwargs["base_url"] = declared.base_url
    elif cfg.provider == "openai_compatible" and cfg.base_url:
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
    usage = usage_counts(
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
    declared = registry.model(cfg.model)
    effort_param = declared.reasoning.param if declared is not None else None
    if declared is not None and effort_param and declared.reasoning.accepts:
        effort = cfg.params.get(effort_param, declared.reasoning.default)
        if effort:
            completion_kwargs[effort_param] = effort
    try:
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
    except (LengthFinishReasonError, ContentFilterFinishReasonError) as exc:
        # .parse() raises on a reply cut at the output limit or withheld by
        # the content filter. The provider billed it, and the completion the
        # error carries is the only place its usage is reported.
        raise PaidParseError(str(exc), _chat_usage(getattr(exc.completion, "usage", None))) from exc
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
    declared = registry.PROVIDERS.get(cfg.provider)
    if declared is not None and declared.wire is Wire.ANTHROPIC_MESSAGES:
        return await _parse_anthropic(cfg, instructions, input_text, response_model, timeout)

    client = _openai_client(cfg, declared)
    if declared is not None and declared.wire is Wire.OPENAI_RESPONSES:
        return await _parse_openai_responses(
            client, cfg, instructions, input_text, response_model, timeout
        )

    # Among the chat-wire providers, the DECLARED MODE decides whether the
    # provider can be asked to enforce a schema. Wire chose the protocol above;
    # this chooses what to ask for within it. Dispatching on the declaration
    # rather than on the provider name is what stops the next json_object
    # provider needing a branch of its own.
    declared_model = registry.model(cfg.model)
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
