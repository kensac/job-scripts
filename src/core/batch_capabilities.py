"""Vendor batch availability and this application's implemented transports."""

from core.providers import registry

# The vendors whose batch protocol core.batch implements, each collected on the
# server's own key for that vendor. A compatible live API does not make
# another vendor's batch protocol or credentials interchangeable.
TRANSPORTS = ("openai", "anthropic", "gemini")


def vendor_support(model: str) -> bool | None:
    declared = registry.model(model)
    provider = registry.provider_of(model)
    if declared is None or provider is None:
        return None
    if declared.batch_supported is not None:
        return declared.batch_supported
    if provider == "openai":
        return registry.PROVIDERS[provider].batch_endpoint is not None
    return None


def unavailable_reason(model: str) -> str | None:
    provider = registry.provider_of(model)
    if provider is None:
        return "model is not declared"
    if registry.PROVIDERS[provider].batch_endpoint is None:
        return "provider has no batch endpoint"
    supported = vendor_support(model)
    if supported is False:
        return "provider does not support batching this model"
    if supported is None:
        return "batch support for this model is unverified"
    if provider not in TRANSPORTS:
        return "provider batch transport is not implemented in this application"
    return None
