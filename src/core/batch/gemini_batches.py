"""Gemini Batch API: submission, status and collection.

Google's OpenAI-compatible endpoint cannot upload a batch file or download
results, so this speaks the native REST API: requests are uploaded as one
JSONL file through the File API, each line naming its request by a `key`, and
results come back as a JSONL file whose lines carry the same key. It shares
the shapes of the modules beside it (BatchSpec in, BatchResult and
BatchProgress out) and none of their transport. A batch's name says which
vendor holds it, so status and collection need no lookup.

REST rather than the google-genai SDK: version 3.6.1 drops the batch's
`batchStats` when it reads a job, and those counts are the only progress the
poller records (core.batch.progress).

Results are returned in the OpenAI Responses receipt shape every consumer
already reads (receipt_usage). Nothing here has run against a live account:
the shapes are the vendor's batch, file and API reference pages, read
2026-11-28.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from typing import Any

lazy import httpx

from core import providers, store
from core.batch.progress import BatchProgress
from core.batch.specs import BatchResult, BatchSpec, wire_id
from core.batch.transport import BatchEventHook, emit_progress, emit_submitted

logger = logging.getLogger(__name__)

# Every batch name is "batches/{id}" (API reference, GenerateContentBatch.name).
# No other vendor's id contains a slash, so the prefix alone says who holds it.
BATCH_ID_PREFIX = "batches/"
_HOST = "https://generativelanguage.googleapis.com"
# "The job has expired because it was running or pending for more than 48
# hours" (batch page). The 24-hour target is best effort, so a batch inside
# this window is still waiting, never abandoned.
COMPLETION_WINDOW_SECONDS = 48 * 3600
# The same bound ai.parse puts on one live request; an upload of a whole wave
# is the slowest call made here.
_REQUEST_TIMEOUT_SECONDS = 120.0

# The vendor's state names, after the BATCH_STATE_ or JOB_STATE_ prefix, in the
# vocabulary ai_batches and the poller use. The REST API spells them
# BATCH_STATE_*; the batch page and the SDK spell them JOB_STATE_*.
_STATUS = {
    "SUCCEEDED": "completed",
    "FAILED": "failed",
    "CANCELLED": "cancelled",
    "EXPIRED": "expired",
    "PENDING": "in_progress",
    "RUNNING": "in_progress",
}


class GeminiError(RuntimeError):
    """A refused REST call, with the vendor's error body kept whole.

    `body` and `code` are what core.fallback.exhaustion_reason reads beside the
    message, so a 402 payment_required is recognised as credit exhaustion.
    """

    def __init__(self, status_code: int, body: str):
        super().__init__(f"{status_code}: {body}")
        self.status_code = status_code
        self.body = body
        try:
            detail = json.loads(body).get("error") or {}
        except ValueError, AttributeError:
            detail = {}
        self.code = detail.get("status") if isinstance(detail, dict) else None


class Client:
    """The REST calls this transport makes, on the server's own key."""

    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None):
        self._key = api_key
        self._http = http or httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS)

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        headers = {"x-goog-api-key": self._key, **kwargs.pop("headers", {})}
        response = await self._http.request(method, url, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise GeminiError(response.status_code, response.text)
        return response

    async def upload(self, payload: bytes, display_name: str) -> str:
        """Upload a JSONL file by the File API's resumable protocol; return its name."""
        start = await self._send(
            "POST",
            f"{_HOST}/upload/v1beta/files",
            headers={
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(len(payload)),
                "X-Goog-Upload-Header-Content-Type": "application/jsonl",
            },
            json={"file": {"display_name": display_name}},
        )
        upload_url = start.headers.get("x-goog-upload-url")
        if not upload_url:
            raise GeminiError(start.status_code, "the upload start returned no upload url")
        done = await self._send(
            "POST",
            upload_url,
            headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
            content=payload,
        )
        return done.json()["file"]["name"]

    async def create(self, model: str, file_name: str, display_name: str) -> dict:
        response = await self._send(
            "POST",
            f"{_HOST}/v1beta/models/{model}:batchGenerateContent",
            json={
                "batch": {
                    "display_name": display_name,
                    "input_config": {"file_name": file_name},
                }
            },
        )
        return response.json()

    async def get(self, name: str) -> dict:
        return (await self._send("GET", f"{_HOST}/v1beta/{name}")).json()

    async def download(self, file_name: str) -> str:
        response = await self._send(
            "GET", f"{_HOST}/download/v1beta/{file_name}:download", params={"alt": "media"}
        )
        return response.text


_batch_client: Client | None = None


def client() -> Client | None:
    global _batch_client
    if _batch_client is None:
        key = os.environ.get(providers.PROVIDERS["gemini"].api_key_env)
        if key:
            _batch_client = Client(key)
    return _batch_client


def holds(batch_id: str) -> bool:
    return batch_id.startswith(BATCH_ID_PREFIX)


def wire_ids(custom_ids: Iterable[str]) -> dict[str, str]:
    """The sent key of each request, mapped to the id the caller knows it by.

    The vendor states no limit on a key, so the OpenAI rule (specs.wire_id)
    is reused: a posting url past 512 characters goes under a digest."""
    return {wire_id(custom_id): custom_id for custom_id in custom_ids}


def _effort(model: str, effort: str) -> str | None:
    declared = providers.model(model)
    if declared is None:
        raise ValueError(f"{model} is not declared")
    reasoning = declared.reasoning
    # An unset effort takes the datasheet's default rather than the vendor's,
    # which is "high" on gemini-4-neon.
    chosen = effort or reasoning.default
    if not chosen:
        return None
    if reasoning.param != "reasoning_effort" or chosen not in reasoning.accepts:
        raise ValueError(f"{model} does not accept effort {chosen!r}")
    return chosen


def request_body(spec: BatchSpec, model: str, effort: str, max_output_tokens: int) -> dict:
    """One native GenerateContentRequest.

    The schema goes in `responseJsonSchema`, which takes JSON Schema as written
    ($defs and $ref included); Gemini ignores keywords it does not support,
    such as minLength, rather than refusing the request. The managed-board
    `no_cache` policy needs nothing here: implicit caching charges no write.
    """
    if spec.endpoint != "/v1/responses":
        raise ValueError(f"{model} has no batch transport for {spec.endpoint}")
    if not spec.input:
        raise ValueError("a generateContent request needs input text")
    config: dict[str, Any] = {
        "responseMimeType": "application/json",
        "responseJsonSchema": spec.schema,
        "maxOutputTokens": max_output_tokens,
    }
    level = _effort(model, effort)
    if level:
        # The REST enum spells the levels in capitals (ThinkingLevel).
        config["thinkingConfig"] = {"thinkingLevel": level.upper()}
    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": spec.input}]}],
        "generationConfig": config,
    }
    if spec.instructions:
        body["systemInstruction"] = {"parts": [{"text": spec.instructions}]}
    return body


def _metadata(job: dict) -> dict:
    return job.get("metadata") or {}


def state(job: dict) -> str:
    """The vendor state without its prefix, e.g. "SUCCEEDED"."""
    raw = str(_metadata(job).get("state") or job.get("state") or "")
    return raw.rsplit("STATE_", 1)[-1]


def _status(job: dict) -> str:
    return _STATUS.get(state(job), "in_progress")


def _count(stats: dict, field: str) -> int:
    # int64 fields arrive as JSON strings.
    try:
        return int(stats.get(field) or 0)
    except TypeError, ValueError:
        return 0


def progress(job: dict) -> BatchProgress:
    stats = _metadata(job).get("batchStats") or {}
    return BatchProgress(
        status=_status(job),
        total=_count(stats, "requestCount"),
        completed=_count(stats, "successfulRequestCount"),
        failed=_count(stats, "failedRequestCount"),
    )


def emit(on_event: BatchEventHook, job: dict) -> None:
    emit_progress(on_event, job["name"], progress(job))


async def submit_chunk(
    gemini: Client,
    specs: list[BatchSpec],
    model: str,
    effort: str,
    max_output_tokens: int,
    on_event: BatchEventHook = None,
) -> str:
    lines = [
        {
            "key": wire_id(spec.custom_id),
            "request": request_body(spec, model, effort, max_output_tokens),
        }
        for spec in specs
    ]
    if len({line["key"] for line in lines}) != len(lines):
        raise ValueError("two requests in one batch share a key")
    payload = "\n".join(json.dumps(line) for line in lines).encode("utf-8")
    display_name = f"jobtracker-{model}-{len(specs)}"
    file_name = await gemini.upload(payload, display_name)
    job = await gemini.create(model, file_name, display_name)
    logger.info(f"Submitted batch {job['name']} with {len(specs)} requests")
    emit(on_event, job)
    emit_submitted(on_event, job["name"], _status(job), specs, max_output_tokens)
    return job["name"]


def receipt_usage(usage: dict) -> dict:
    """usageMetadata in the Responses receipt shape (core.batch.collection).

    promptTokenCount already includes cachedContentTokenCount. Thinking
    (thoughtsTokenCount) is billed as output and reported beside
    candidatesTokenCount, so it is added into output_tokens and also kept as
    reasoning_tokens, the subset every other receipt reports.
    """
    prompt = usage.get("promptTokenCount") or 0
    thoughts = usage.get("thoughtsTokenCount") or 0
    output = (usage.get("candidatesTokenCount") or 0) + thoughts
    return {
        "input_tokens": prompt,
        "output_tokens": output,
        "total_tokens": prompt + output,
        "input_tokens_details": {
            "cached_tokens": usage.get("cachedContentTokenCount") or 0,
            # Implicit caching writes nothing billable.
            "cache_write_tokens": 0,
        },
        "output_tokens_details": {"reasoning_tokens": thoughts},
    }


def _status_text(error: Any) -> str:
    """A google.rpc.Status as "STATUS: message", so a stored error carries the
    code core.fallback matches on as well as the words."""
    if not isinstance(error, dict):
        return str(error)
    status, message = error.get("status"), error.get("message")
    if status and message:
        return f"{status}: {message}"
    return str(message or status or error.get("code") or "request failed")


def _read_response(result: BatchResult, response: dict) -> None:
    usage = response.get("usageMetadata")
    result.usage = receipt_usage(usage) if usage else None
    candidates = response.get("candidates") or []
    if not candidates:
        blocked = (response.get("promptFeedback") or {}).get("blockReason")
        result.error = f"prompt blocked: {blocked}" if blocked else "no candidates"
        return
    first = candidates[0]
    result.finish_reason = first.get("finishReason")
    parts = (first.get("content") or {}).get("parts") or []
    texts = [p["text"] for p in parts if p.get("text") is not None and not p.get("thought")]
    result.text = "".join(texts) if texts else None
    if result.text is None:
        result.error = "no output text"


def _output(job: dict) -> dict:
    """Where the results sit. The REST reference puts them in metadata.output;
    the batch page's examples read them from the operation's `response`."""
    return _metadata(job).get("output") or job.get("response") or {}


async def _lines(gemini: Client, job: dict) -> list[tuple[str | None, dict]]:
    """(key, line) for every result, from the result file or inline."""
    output = _output(job)
    found: list[tuple[str | None, dict]] = []
    responses_file = output.get("responsesFile")
    if responses_file:
        text = await gemini.download(responses_file)
        for raw in text.splitlines():
            if raw.strip():
                line = json.loads(raw)
                found.append((line.get("key"), line))
    inline = (output.get("inlinedResponses") or {}).get("inlinedResponses") or []
    for line in inline:
        found.append(((line.get("metadata") or {}).get("key"), line))
    return found


async def collect(
    gemini: Client,
    job: dict,
    results: dict[str, BatchResult],
    known: dict[str, str],
    create_missing: bool = False,
) -> dict[str, BatchResult]:
    """Read a finished job's results into `results`, keyed by the caller's ids.

    A cancelled or failed job keeps the answers it finished; an expired one has
    none. A line whose key maps to no known request is kept under the sent key
    with an error rather than dropped, so the paid answer stays visible.
    """
    name = job["name"]
    for key, line in await _lines(gemini, job):
        custom_id = known.get(key) if key else None
        result = results.get(custom_id) if custom_id else None
        if result is None:
            stored_as = custom_id or key
            if not create_missing or not stored_as:
                continue
            result = results.setdefault(stored_as, BatchResult(stored_as))
            if custom_id is None:
                result.error = "result names no submitted request"
                continue
        if line.get("error"):
            result.error = _status_text(line["error"])
            continue
        _read_response(result, line.get("response") or {})

    status = _status(job)
    job_error = _status_text(job["error"]) if job.get("error") else None
    if status != "completed":
        # A request with no answer and no error of its own takes the job's
        # reason, as the OpenAI collector does for a batch-level rejection.
        for result in results.values():
            if result.text is None and result.error is None:
                result.error = job_error or f"batch {status}"
    for result in results.values():
        if result.batch_id is None:
            result.batch_id = name
    errors = {cid: r.error for cid, r in results.items() if r.error and r.batch_id == name}
    if job_error and not errors:
        errors[""] = job_error
    elif status != "completed" and not errors:
        # Nothing came back to carry the reason: an expired job returns no results.
        errors[""] = f"batch {status}"
    if errors:
        try:
            store.record_batch_errors(name, errors)
        except Exception as exc:
            logger.warning(f"Failed to record batch errors for {name}: {exc}")
    return results
