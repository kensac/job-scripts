"""Build verification requests and identify the exact question asked."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from api import managed_boards, model_fallback
from api.task_config import configured_model, configured_shape
from core import routing
from core.answers import VERIFICATION_REQUEST, VerifyVerdict, joint_verification
from core.batch.specs import BatchSpec, structured_response_spec
from core.filters import build_custom_input
from core.shapes import VERIFY_TASK

# The effort a question hash records: the shape's, with its fallback.
_EFFORT = VERIFY_TASK.effort or "low"


def verification_axes(parsed: VerifyVerdict) -> tuple[tuple[str, bool, str], ...]:
    """The two verdicts one verification answer settles, as (check type,
    rejected, reason): closed, then clearance."""
    return (
        ("closed", parsed.is_closed, parsed.closed_reason),
        ("clearance", parsed.requires_clearance_or_restrictions, parsed.clearance_reason),
    )


def _verification_spec(url: str, content: str, context: dict | None = None) -> BatchSpec:
    return structured_response_spec(
        url,
        VERIFICATION_REQUEST.instructions,
        VERIFICATION_REQUEST.build_input(content),
        VERIFICATION_REQUEST.response_model,
        context=context,
    )


def _row_context(row: dict[str, Any]) -> dict[str, Any]:
    """What a new-posting request carries to the verdicts its answer writes."""
    return {
        key: row[key]
        for key in ("company", "title", "needs_closed", "needs_clearance", "page_fetch_id")
    }


def _submission_model() -> tuple[str, str, str | None]:
    """The model and effort run_batched will submit the new-posting sweep with,
    and the model routing chose when that one is a fallback from it."""
    shape = configured_shape(VERIFY_TASK)
    chosen = model_fallback.route(
        shape, override=configured_model(VERIFY_TASK.purpose), keyed=routing.keyed_providers()
    )
    effort = str(chosen.params.get("reasoning_effort") or shape.resolved_effort() or "")
    return chosen.model, effort, chosen.fallback_from


def _joint_spec(
    row: dict[str, Any],
    questions: list[managed_boards.BoardQuestion],
    model: str,
    effort: str,
) -> BatchSpec:
    """Verification plus the boards' questions, reading the posting once."""
    instructions, response_model = joint_verification(
        {question.board_id: question.criteria for question in questions}
    )
    content = VERIFICATION_REQUEST.build_input(row["input_content"])
    return structured_response_spec(
        row["url"],
        instructions,
        build_custom_input(row["company"], row["title"], content),
        response_model,
        context={
            **_row_context(row),
            "model": model,
            "effort": effort,
            "verify_question": question_sha256(
                model, _verification_spec(row["url"], row["input_content"])
            ),
            "boards": [
                {"board_id": q.board_id, "prompt_hash": q.prompt_hash, "model": q.model}
                for q in questions
            ],
        },
    )


def question_sha256(model: str | None, request: BatchSpec | None) -> str | None:
    """Identity of the question a verification answers, or None if unknown.

    Everything that could change the answer is in it: the model, the effort,
    the schema, the instructions and the exact page text. Hashed from the
    request as submitted (a collected result carries its frozen snapshot), so
    a prompt edit or a model change is a different question and is paid for.
    """
    if not model or request is None:
        return None
    digest = hashlib.sha256()
    for part in (
        model,
        _EFFORT,
        request.schema_name,
        json.dumps(request.schema, sort_keys=True),
        request.instructions,
        request.input,
    ):
        digest.update(part.encode())
        digest.update(b"\0")
    return digest.hexdigest()
