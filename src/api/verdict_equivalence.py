"""The models whose verdicts a reader accepts as `model`'s own
(app_config verdict_model_equivalence, core.verdicts.equivalence)."""

from __future__ import annotations

from api.config_keys.boards import VERDICT_MODEL_EQUIVALENCE


def answering_models(kind: str, model: str) -> list[str]:
    return VERDICT_MODEL_EQUIVALENCE.read().answering(kind, model)
