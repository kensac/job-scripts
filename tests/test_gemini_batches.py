"""The Gemini batch transport against recorded REST shapes.

Responses shaped like the vendor's batch and file references (read
2026-11-28) go through an httpx mock transport, so the upload protocol, the
request each line carries, the key a posting url is sent under, the receipt
every consumer reads and the windows the poller judges by all run as they
would against the vendor. No live account was available.
"""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest
from pydantic import BaseModel

from core import batch, pricing
from core.batch import gemini_batches
from core.batch.specs import wire_id

URL = "https://boards.greenhouse.io/acme/jobs/1234567?" + "gh_src=" + "x" * 600
MODEL = "gemini-3.5-flash-lite"
BATCH = "batches/rec123"
FILE = "files/input-1"
RESULTS = "files/results-1"
UPLOAD_URL = "https://generativelanguage.googleapis.com/upload/v1beta/files?upload_id=abc"


class Verdict(BaseModel):
    keep: bool
    reason: str


def _job(state: str, *, output: bool = False, error: dict | None = None) -> dict:
    job: dict = {
        "name": BATCH,
        "metadata": {
            "@type": "type.googleapis.com/google.ai.generativelanguage.v1main.GenerateContentBatch",
            "model": f"models/{MODEL}",
            "state": f"BATCH_STATE_{state}",
            # int64 counts arrive as strings.
            "batchStats": {
                "requestCount": "2",
                "successfulRequestCount": "1" if state == "SUCCEEDED" else "0",
                "failedRequestCount": "1" if state == "SUCCEEDED" else "0",
                "pendingRequestCount": "0" if state == "SUCCEEDED" else "2",
            },
        },
    }
    if output:
        job["metadata"]["output"] = {"responsesFile": RESULTS}
    if error:
        job["error"] = error
    return job


def _results() -> str:
    ok = {
        "key": wire_id(URL),
        "response": {
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [
                            {"text": "weighing it", "thought": True},
                            {"text": '{"keep": true, "reason": "fits"}'},
                        ],
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 2200,
                "cachedContentTokenCount": 1200,
                "candidatesTokenCount": 100,
                "thoughtsTokenCount": 300,
                "totalTokenCount": 2600,
            },
        },
    }
    failed = {
        "key": "plain_id",
        "error": {
            "code": 402,
            "message": "Your Prepay credit balance is depleted.",
            "status": "PAYMENT_REQUIRED",
        },
    }
    stray = {"key": "never-sent", "response": {"candidates": []}}
    return "\n".join(json.dumps(line) for line in (ok, failed, stray)) + "\n"


@pytest.fixture
def vendor(monkeypatch):
    seen: dict = {"state": "RUNNING", "error": None, "output": False, "calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["calls"].append((request.method, str(request.url)))
        assert request.headers["x-goog-api-key"] == "test"
        path = request.url.path
        if path == "/upload/v1beta/files" and "upload_id" not in str(request.url):
            assert request.headers["X-Goog-Upload-Command"] == "start"
            seen["upload_length"] = int(request.headers["X-Goog-Upload-Header-Content-Length"])
            return httpx.Response(200, headers={"x-goog-upload-url": UPLOAD_URL}, json={})
        if "upload_id" in str(request.url):
            assert request.headers["X-Goog-Upload-Command"] == "upload, finalize"
            seen["jsonl"] = [json.loads(line) for line in request.content.decode().splitlines()]
            assert len(request.content) == seen["upload_length"]
            return httpx.Response(200, json={"file": {"name": FILE}})
        if path == f"/v1beta/models/{MODEL}:batchGenerateContent":
            seen["create"] = json.loads(request.content)
            return httpx.Response(200, json=_job("PENDING"))
        if path == f"/download/v1beta/{RESULTS}:download":
            assert request.url.params["alt"] == "media"
            return httpx.Response(200, text=_results())
        if path == f"/v1beta/{BATCH}":
            return httpx.Response(
                200, json=_job(seen["state"], output=seen["output"], error=seen["error"])
            )
        return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})

    client = gemini_batches.Client(
        "test", httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    monkeypatch.setattr(gemini_batches, "_batch_client", client)
    monkeypatch.setattr(batch, "_client", lambda: pytest.fail("reached the OpenAI client"))
    recorded: dict = {}
    monkeypatch.setattr(
        gemini_batches.store, "record_batch_errors", lambda bid, errors: recorded.update(errors)
    )
    seen["recorded"] = recorded
    # The submitting task's frozen requests (store.submitted_custom_ids).
    monkeypatch.setattr(batch.store, "submitted_custom_ids", lambda _: [URL, "plain_id"])
    return seen


def _specs() -> list[batch.BatchSpec]:
    return [
        batch.structured_response_spec(URL, "Judge the posting.", "posting text", Verdict),
        batch.structured_response_spec(
            "plain_id",
            "Judge the posting.",
            "other text",
            Verdict,
            context={"prompt_cache_policy": "no_cache"},
        ),
    ]


def test_a_batch_name_says_gemini_holds_it():
    assert gemini_batches.holds(BATCH)
    assert batch.holder(BATCH) == "gemini"
    assert batch.holder("msgbatch_01x") == "anthropic"
    assert batch.holder("batch_68f0") == "openai"
    assert not gemini_batches.holds("batch_68f0")


def test_a_gemini_batch_gets_its_own_48_hour_window():
    """Its 24-hour target is best effort; the vendor expires a job at 48."""
    assert batch.completion_window_seconds(BATCH) == 48 * 3600
    assert batch.completion_window_seconds("batch_68f0") == 24 * 3600
    assert batch.completion_window_seconds("msgbatch_01x") == 24 * 3600
    assert batch.completion_windows() == {
        "openai": 24 * 3600,
        "anthropic": 24 * 3600,
        "gemini": 48 * 3600,
    }


@pytest.mark.asyncio
async def test_a_batch_round_trips_under_the_callers_ids(vendor):
    ids = await batch.submit_batches(_specs(), MODEL, "low", 512)
    assert ids == [BATCH]

    assert vendor["create"]["batch"]["input_config"] == {"file_name": FILE}
    lines = vendor["jsonl"]
    assert [line["key"] for line in lines] == [wire_id(URL), "plain_id"]
    assert len(lines[0]["key"]) < len(URL)
    request = lines[0]["request"]
    assert request["systemInstruction"] == {"parts": [{"text": "Judge the posting."}]}
    assert request["contents"] == [{"role": "user", "parts": [{"text": "posting text"}]}]
    config = request["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"]["properties"]["keep"]["type"] == "boolean"
    assert config["maxOutputTokens"] == 512
    assert config["thinkingConfig"] == {"thinkingLevel": "LOW"}

    progress = await batch.batch_progress(ids)
    assert (progress[BATCH].status, progress[BATCH].total) == ("in_progress", 2)
    results, unfinished = await batch.collect_finished_batches(ids)
    assert results == [] and unfinished == ids

    vendor["state"], vendor["output"] = "SUCCEEDED", True
    progress = await batch.batch_progress(ids)
    assert (progress[BATCH].status, progress[BATCH].completed) == ("completed", 1)
    assert progress[BATCH].failed == 1
    results, unfinished = await batch.collect_finished_batches(ids)
    assert unfinished == []
    by_id = {r.custom_id: r for r in results}

    answered = by_id[URL]
    assert Verdict.model_validate_json(answered.text or "").keep is True
    assert answered.finish_reason == "STOP"
    assert answered.batch_id == BATCH

    # The vendor's own words, with the status that marks credit exhaustion.
    assert by_id["plain_id"].error == "PAYMENT_REQUIRED: Your Prepay credit balance is depleted."
    assert by_id["never-sent"].error == "result names no submitted request"
    assert vendor["recorded"]["plain_id"].startswith("PAYMENT_REQUIRED")


@pytest.mark.asyncio
async def test_thinking_is_billed_as_output_and_cache_reads_at_the_cached_rate(vendor):
    vendor["state"], vendor["output"] = "SUCCEEDED", True
    results, _ = await batch.collect_finished_batches([BATCH])
    usage = next(r for r in results if r.custom_id == URL).usage or {}
    assert usage["input_tokens"] == 2200
    assert usage["output_tokens"] == 400
    assert usage["total_tokens"] == 2600
    assert usage["input_tokens_details"] == {"cached_tokens": 1200, "cache_write_tokens": 0}
    assert usage["output_tokens_details"] == {"reasoning_tokens": 300}

    from api import ai

    normalized = ai.batch_usage(usage)
    assert normalized["reasoning_tokens"] == 300
    cost = pricing.estimate_cost_usd(
        MODEL, 2200, 400, cached_tokens=1200, cache_write_tokens=0, batched=True
    )
    assert cost == (1000 * Decimal("0.30") + 1200 * Decimal("0.03") + 400 * Decimal("2.50")) / (
        2 * 10**6
    )


@pytest.mark.asyncio
async def test_an_expired_job_is_collected_with_its_reason_and_no_answers(vendor):
    vendor["state"] = "EXPIRED"
    results, unfinished = await batch.collect_finished_batches([BATCH])
    assert results == [] and unfinished == []
    assert vendor["recorded"] == {"": "batch expired"}


@pytest.mark.asyncio
async def test_a_failed_job_keeps_the_vendors_reason(vendor):
    vendor["state"] = "FAILED"
    vendor["error"] = {"code": 400, "message": "bad input file", "status": "INVALID_ARGUMENT"}
    results, unfinished = await batch.collect_finished_batches([BATCH])
    assert results == [] and unfinished == []
    assert vendor["recorded"] == {"": "INVALID_ARGUMENT: bad input file"}


@pytest.mark.asyncio
async def test_a_cancelled_job_keeps_the_answers_it_finished(vendor):
    vendor["state"], vendor["output"] = "CANCELLED", True
    results, _ = await batch.collect_finished_batches([BATCH])
    by_id = {r.custom_id: r for r in results}
    assert by_id[URL].text is not None and by_id[URL].error is None


@pytest.mark.asyncio
async def test_an_effort_the_model_refuses_sends_nothing(vendor):
    with pytest.raises(ValueError, match="effort"):
        await batch.submit_batches(_specs(), "gemini-3.8-flash", "minimal", 512)
    assert vendor["calls"] == []


def test_an_unset_effort_takes_the_datasheet_default_not_the_vendors():
    spec = _specs()[0]
    body = gemini_batches.request_body(spec, "gemini-4-neon", "", 512)
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}


def test_an_embedding_request_has_no_gemini_transport():
    spec = batch.BatchSpec("e", input="text", endpoint="/v1/embeddings")
    with pytest.raises(ValueError, match="no batch transport"):
        gemini_batches.request_body(spec, MODEL, "low", 512)


def test_a_refused_call_keeps_the_body_for_exhaustion_matching():
    from core.fallback import exhaustion_reason

    body = (
        '{"error": {"code": 402, "message": "Your Prepay credit balance is depleted.", '
        '"status": "PAYMENT_REQUIRED"}}'
    )
    error = gemini_batches.GeminiError(402, body)
    assert error.code == "PAYMENT_REQUIRED"
    assert exhaustion_reason("gemini", error) is not None


@pytest.mark.asyncio
async def test_a_refused_submission_is_reported_as_exhaustion(monkeypatch):
    from core.fallback import ProviderExhausted

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            402,
            json={
                "error": {
                    "code": 402,
                    "message": "Your Prepay credit balance is depleted.",
                    "status": "PAYMENT_REQUIRED",
                }
            },
        )

    client = gemini_batches.Client(
        "test", httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    monkeypatch.setattr(gemini_batches, "_batch_client", client)
    with pytest.raises(ProviderExhausted) as refused:
        await batch.submit_batches(_specs(), MODEL, "low", 512)
    assert refused.value.provider == "gemini"
    assert len(refused.value.unsubmitted) == 2
