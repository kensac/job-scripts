"""Provider batch output collection: each result mapped back to the request it
answers (by the submitting task's frozen ids where the wire id was hashed),
and durable receipts of the errors a batch returned."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

lazy from openai import AsyncOpenAI
lazy from openai.types import Batch

from core.batch.specs import BatchResult, wire_id
from core.pool import connection

logger = logging.getLogger(__name__)


def _extract_output_text(body: dict) -> str | None:
    for item in body.get("output", []):
        if item.get("type") == "message":
            for content in item.get("content", []):
                if content.get("type") == "output_text":
                    return content.get("text")
    return None


def _line_error(obj: dict) -> str | None:
    """The provider's reason for a failed result line, wherever it sits.

    A request the provider refused over HTTP carries `error: null` and the
    reason in `response.body.error`. Reading only the top-level field stored
    all 33,365 request errors of 2026-10-31 as "batch error", during the
    hours the provider was refusing submissions for a billing hard limit.
    """
    if obj.get("error"):
        return str(obj["error"])
    resp = obj.get("response") or {}
    if resp.get("status_code") == 200:
        return None
    body = resp.get("body")
    detail = body.get("error") if isinstance(body, dict) else None
    message = detail.get("message") if isinstance(detail, dict) else detail
    status = resp.get("status_code")
    if message:
        return f"{status}: {message}" if status else str(message)
    return str(status) if status else None


def jsonl(text: str) -> Iterator[dict]:
    """Each record of a result file. Split on the newline alone: splitlines()
    also breaks on U+2028 and U+0085, which JSON allows raw inside a string."""
    for line in text.split("\n"):
        if line.strip():
            yield json.loads(line)


def _unanswered(result: BatchResult) -> bool:
    return result.text is None


def _result_for(
    results: dict[str, BatchResult], custom_id: str | None, create_missing: bool
) -> BatchResult | None:
    """The result a line answers. A line for a request the caller did not pass
    is kept only when it asked for unknown ids to be created."""
    result = results.get(custom_id) if custom_id is not None else None
    if result is None and create_missing and custom_id:
        result = results.setdefault(custom_id, BatchResult(custom_id))
    return result


def _read_response(result: BatchResult, body: dict) -> None:
    result.usage = body.get("usage")
    result.text = _extract_output_text(body)
    incomplete = body.get("incomplete_details") or {}
    result.finish_reason = incomplete.get("reason") or body.get("status")
    if result.text is None:
        result.error = "no output text"


def _originals(results: dict[str, BatchResult], batch_id: str):
    """Maps the id a line names back to the id it was submitted for. Only a
    hashed id (specs.wire_id) differs; the first one read loads the
    submitting task's frozen ids when the caller passed none."""
    known = {wire_id(custom_id): custom_id for custom_id in results}
    loaded = False

    def original(custom_id: str | None) -> str | None:
        nonlocal loaded
        if custom_id and custom_id.startswith("h-") and custom_id not in known and not loaded:
            loaded = True
            known.update({wire_id(c): c for c in submitted_custom_ids(batch_id)})
        return known.get(custom_id, custom_id) if custom_id else custom_id

    return original


async def _collect_batch(
    client: AsyncOpenAI,
    batch: Batch,
    results: dict[str, BatchResult],
    create_missing: bool = False,
) -> dict[str, BatchResult]:
    original = _originals(results, batch.id)
    if batch.output_file_id:
        content = await client.files.content(batch.output_file_id)
        for obj in jsonl(content.text):
            result = _result_for(results, original(obj.get("custom_id")), create_missing)
            if result is None:
                continue
            resp = obj.get("response")
            if obj.get("error") or not resp or resp.get("status_code") != 200:
                result.error = _line_error(obj) or "unknown"
            else:
                _read_response(result, resp.get("body", {}))

    if batch.error_file_id:
        try:
            err_content = await client.files.content(batch.error_file_id)
            for obj in jsonl(err_content.text):
                result = _result_for(results, original(obj.get("custom_id")), create_missing)
                if result is not None and _unanswered(result):
                    result.error = _line_error(obj) or "batch error"
        except Exception as exc:
            logger.warning(f"Failed to read batch error file: {exc}")

    # An expired or cancelled batch still returns the requests it finished,
    # so only a request with no answer and no error of its own is marked.
    if batch.status != "completed":
        for result in results.values():
            if _unanswered(result) and result.error is None:
                result.error = f"batch {batch.status}"

    stamp_batch(results, batch.id)
    _record_errors(batch, results)
    return results


def stamp_batch(results: dict[str, BatchResult], batch_id: str) -> None:
    """Name `batch_id` on every result not already claimed by another batch."""
    for result in results.values():
        if result.batch_id is None:
            result.batch_id = batch_id


def batch_errors(results: dict[str, BatchResult], batch_id: str) -> dict[str, str]:
    """Each error this batch's own results carry, by custom_id."""
    return {cid: r.error for cid, r in results.items() if r.error and r.batch_id == batch_id}


def record_errors(batch_id: str, errors: dict[str, str]) -> None:
    """Store a batch's errors as the provider wrote them (record_batch_errors).

    A failed write is logged, not raised: the results are collected either
    way, and losing them over their receipt would be worse."""
    if not errors:
        return
    try:
        record_batch_errors(batch_id, errors)
    except Exception as exc:
        logger.warning(f"Failed to record batch errors for {batch_id}: {exc}")


def _record_errors(batch: Batch, results: dict[str, BatchResult]) -> None:
    """Every error this batch returned, stored as the provider wrote it.

    Per-request errors come from the error file. A batch-level rejection
    (validation failed before any request ran) arrives on the batch object
    with no error file at all, and is the reason for a batch that failed
    whole; it is written onto every result and stored once under an empty
    custom_id, so the whole failure keeps its reason.
    """
    rejections = getattr(getattr(batch, "errors", None), "data", None) or []
    messages = [getattr(e, "message", None) or str(e) for e in rejections]
    placeholder = f"batch {batch.status}"
    for result in results.values():
        if _unanswered(result) and messages and result.error in (None, "", placeholder):
            result.error = "; ".join(messages)
    errors = batch_errors(results, batch.id)
    if messages and not errors:
        errors = {"": "; ".join(messages)}
    record_errors(batch.id, errors)


def submitted_custom_ids(provider_batch_id: str) -> list[str]:
    """The ids of the requests frozen for the task that submitted this batch.

    A superset of the batch's own requests when the task submitted several
    waves, which is all a caller mapping results back by id needs."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT q.custom_id FROM ai_batches b JOIN batch_requests q ON q.task_id = b.task_id "
            "WHERE b.provider_batch_id = %s",
            (provider_batch_id,),
        )
        return [row["custom_id"] for row in cur.fetchall()]


def record_batch_errors(provider_batch_id: str, errors: dict[str, str]) -> None:
    """Every per-request error a batch returned, as the provider wrote it.

    The batch row counts failures; only the text says whether the submission
    was rejected (every request, one reason) or a few inputs were bad. It was
    read at collection and dropped by every handler that skips errored
    results, so 21,525 failed requirements requests on 2026-09-04 left no
    reason anywhere. Stored whole.
    """
    rows = [(provider_batch_id, cid, err) for cid, err in errors.items() if err]
    if not rows:
        return
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO ai_batch_errors (provider_batch_id, custom_id, error) VALUES (%s, %s, %s)",
            rows,
        )
