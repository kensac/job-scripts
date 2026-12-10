"""What the extension may do for one adapter: the extension policy setting
(api.config_keys.extension) resolved into the configuration it is served."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel

from api.config_keys.extension import ExtensionPolicy


class FeatureAvailability(BaseModel):
    allowed: bool
    reason: Literal["FEATURE_DISABLED", "ADAPTER_DISABLED"] | None


class ExtensionAvailability(BaseModel):
    autofill: FeatureAvailability
    ai_suggestions: FeatureAvailability
    resume_upload: FeatureAvailability
    auto_advance: FeatureAvailability


class ExtensionConfig(BaseModel):
    schema_version: Literal[1] = 1
    revision: str
    adapter: str
    max_age_seconds: int
    features: ExtensionAvailability


def resolve(policy: ExtensionPolicy, adapter: str) -> ExtensionConfig:
    # Hash the effective response, so rollback to an earlier policy restores
    # its revision. There is no mutable version counter to race with a write.
    blocked = adapter in policy.disabled_adapters
    features = {}
    for name, enabled in policy.features.model_dump().items():
        reason = (
            "ADAPTER_DISABLED"
            if blocked
            else ("FEATURE_DISABLED" if not policy.features.autofill or not enabled else None)
        )
        features[name] = {"allowed": reason is None, "reason": reason}
    payload = {
        "schema_version": 1,
        "adapter": adapter,
        "max_age_seconds": policy.max_age_seconds,
        "features": features,
    }
    revision = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return ExtensionConfig.model_validate({**payload, "revision": revision})
