"""An answer and the model call that paid for it, as the writers record
them, and every answer of a posting read back with what it points at."""

from __future__ import annotations

from typing import Any

from api import db, model_calls
from core import page_fetches
from core.verdicts import inputs
from core.verdicts.ledger import add_ai_result


def paid_answer(
    url: str,
    status: str = "passed",
    *,
    check_type: str,
    model: str | None,
    usage: dict[str, int],
    batch_id: str | None = None,
    **columns,
) -> int:
    """An answer and the call that paid for it, as the writers record them: a
    batch item through the ledger's writer, which the answer finds on insert
    by (batch_id, url), or a live call the answer names. Empty usage is a
    sibling answer of a call already recorded."""
    call = model_calls.Call(
        "verify",
        model,
        model_calls.FLEET,
        "server",
        usage,
        provider_batch_id=batch_id,
        custom_id=url if batch_id else None,
    )
    call_id = None
    if batch_id:
        model_calls.record([call])
    else:
        call_id = model_calls.record_live(call)
    return add_ai_result(
        url,
        status,
        "",
        check_type,
        model=model,
        batch_id=batch_id,
        model_call_id=call_id,
        **columns,
    )


def answer_pointers(url: str) -> list[dict[str, Any]]:
    """Every answer for `url` in id order, with what it points at: `rebuilt`
    is its input as core.verdicts.inputs rebuilds it from its fetch's resolved
    text, and `call_tokens` its call's."""
    answers = db.query(
        """
        SELECT q.id, q.check_type, q.page_fetch_id, q.model_call_id,
               m.total_tokens AS call_tokens, m.duration_ms AS call_duration_ms
        FROM ai_queries q
        LEFT JOIN model_calls m ON m.id = q.model_call_id
        WHERE q.url = %s ORDER BY q.id
        """,
        (url,),
    )
    for answer in answers:
        text = (
            page_fetches.text_of(answer["page_fetch_id"])
            if answer["page_fetch_id"] is not None
            else None
        )
        rebuilt = db.query_one(
            f"SELECT {inputs.sql('q', '%(text)s::text')} AS rebuilt "
            "FROM ai_queries q WHERE q.id = %(id)s",
            {"text": text, "id": answer.pop("id")},
        )
        answer["rebuilt"] = rebuilt["rebuilt"] if rebuilt else None
    return answers
