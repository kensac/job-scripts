"""A task the instance holds no model key for, so it can never run."""

from __future__ import annotations

from typing import Any

from api.task_config import configured_model
from core import routing
from core.providers import registry
from core.routing import NoEligibleModel
from core.shapes import SHAPES

# Boards show only postings whose closed (and, while the check applies,
# clearance) verdicts passed (api.board.eligibility), and verification writes
# both. Without it every board is empty, which nothing else on a page explains.
_CRITICAL = {"verify"}


def _detect_task_models() -> list[dict[str, Any]]:
    """`task_model_unkeyed` for each task no provider key on this host can run:
    its chosen model's provider has no key, or, with no choice made, neither
    has any of its sanctioned models' or alternates' providers. A chosen model
    is reported, never replaced: the choice is the administrator's."""
    keyed = routing.keyed_providers()
    found = []
    for purpose, shape in SHAPES.items():
        chosen = configured_model(purpose)
        if chosen:
            provider = registry.provider_of(chosen)
            if provider is None or provider in keyed:
                continue
            why = (
                f"it is set to {chosen}, and {registry.PROVIDERS[provider].api_key_env} "
                "is not set on this instance. Set that key, or choose another model on "
                "the task models page"
            )
        else:
            try:
                routing.resolve(shape, keyed=keyed)
                continue
            except NoEligibleModel as exc:
                why = str(exc)
        label = shape.label or purpose
        found.append(
            {
                "kind": "task_model_unkeyed",
                "subject": purpose,
                "severity": "critical" if purpose in _CRITICAL else "warning",
                "message": f"{label} cannot run: {why}.",
                "detail": {"purpose": purpose, "model": chosen, "keyed": sorted(keyed)},
            }
        )
    return found
