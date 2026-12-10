"""The extension policy setting: its value type and its admin metadata.

The policy is what an administrator may turn off in the shipped extension
(its features, the adapters it reads forms with) and how long the extension
may cache that answer. api.apply.policy resolves it for one adapter.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from api.config_types import ConfigKey, by_key

AdapterId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class ExtensionFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    autofill: bool = True
    ai_suggestions: bool = True
    resume_upload: bool = True
    auto_advance: bool = True


class ExtensionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    features: ExtensionFeatures = Field(default_factory=ExtensionFeatures)
    disabled_adapters: list[AdapterId] = Field(default_factory=list, max_length=256)
    # Five minutes is the initial operational choice for revocation delay,
    # not a browser guarantee. Keep it editable with the policy it expires.
    max_age_seconds: int = Field(default=300, ge=0, le=86400)


EXTENSION_POLICY = ConfigKey[ExtensionPolicy](
    key="extension_policy",
    label="Extension policy",
    tier="basic",
    kind="policy",
    section="Extension",
    default=ExtensionPolicy().model_dump(mode="json"),
    value_type=ExtensionPolicy,
    help="Controls bundled extension features and disables adapters by reader ID. "
    "One atomic policy; no scripts, selectors or navigation commands. "
    "Requires an extension supporting configuration schema 1; older releases ignore it.",
)

CONFIG_KEYS = by_key(
    EXTENSION_POLICY,
)
