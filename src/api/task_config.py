"""The model an administrator has configured for a task, if any, and the
one writer of `task_model_overrides`.

Below the handlers and the task models page, which records a choice through
`set_model`. It was inside the task runtime, which meant `api.budget` had to
import a handler module to price the fleet at the models the fleet is
actually running.
"""

from __future__ import annotations

import logging
from dataclasses import replace

from api import db
from api.config_keys.catalog import (
    CLASSIFY_LOCATIONS_MAX_OUTPUT_TOKENS,
    CLASSIFY_LOCATIONS_PER_CYCLE,
    COMP_EXTRACT_PER_CYCLE,
    REQUIREMENTS_EXTRACT_PER_CYCLE,
)
from api.config_keys.mail import MAIL_CLASSIFY_PER_CYCLE
from api.config_types import ConfigKey
from core.routing import TaskShape

logger = logging.getLogger(__name__)


# The setting holding each task's per-cycle size. The sweep and the
# fleet budget both read per_cycle through configured_shape, so the cycle the
# budget prices is the cycle the sweep runs.
PER_CYCLE_KEYS: dict[str, ConfigKey[int]] = {
    "comp": COMP_EXTRACT_PER_CYCLE,
    "requirements": REQUIREMENTS_EXTRACT_PER_CYCLE,
    "locations": CLASSIFY_LOCATIONS_PER_CYCLE,
    "mail_classify": MAIL_CLASSIFY_PER_CYCLE,
    "mail_classify_backfill": MAIL_CLASSIFY_PER_CYCLE,
}


def configured_shape(shape: TaskShape) -> TaskShape:
    setting = PER_CYCLE_KEYS.get(shape.purpose)
    if setting is not None:
        shape = replace(shape, per_cycle=setting.read())
    if shape.purpose == "locations":
        shape = replace(shape, max_output_tokens=CLASSIFY_LOCATIONS_MAX_OUTPUT_TOKENS.read())
    return shape


def configured_model(purpose: str) -> str | None:
    """The model a person has configured for this task, if any.

    Read here rather than inside resolve() because core does not import api and
    an override lives in the database. resolve() takes it as an argument and
    stays a pure function of the declaration plus one value, which is what lets
    the configuration screen ask "what would this do" without a write.

    Latest row wins, and the table is append-only, so the history a monthly
    review needs is the table itself rather than something reconstructed.
    Returns None on any failure: a configuration lookup that cannot be read
    must fall back to the call site's own judgment rather than stopping a sweep.
    """
    try:
        row = db.query_one(
            "SELECT model FROM task_model_overrides WHERE purpose = %s ORDER BY id DESC LIMIT 1",
            (purpose,),
        )
    except Exception:
        logger.warning(f"could not read the configured model for {purpose}", exc_info=True)
        return None
    return (row or {}).get("model") or None


def set_model(
    shape: TaskShape,
    model: str | None,
    *,
    reason: str | None,
    acknowledged_cost: bool,
    changed_by: int,
) -> None:
    """Record a model for this task, or clear the choice with None.

    Appends a row rather than changing one, so the table is the history a
    monthly review reads. A model outside the shape's sanctioned candidates is
    recorded as such, so the row itself says an override was made rather than
    leaving it to be re-derived against a sanctioned list that has since
    moved. Whether the model can run the task is the caller's check, made
    before this."""
    db.execute(
        "INSERT INTO task_model_overrides (purpose, model, overrode_sanctioned, reason, "
        "acknowledged_cost, changed_by) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            shape.purpose,
            model,
            bool(model) and model not in shape.candidates,
            reason,
            acknowledged_cost,
            changed_by,
        ),
    )
