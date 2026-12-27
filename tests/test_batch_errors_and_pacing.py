"""Every error a batch returns is stored; the whole-failure alert says why and
resolves on recovery; a host that blocks bursts is drip-fed.

On 2026-09-04, 49 requirements batches failed every request and nothing kept
the provider's reason; the alert then outlived the fix by the rest of the
24h window. The same day www.tesla.com blocked 19 of 32 fetches after
serving 12 in one hour.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import db, fetching, hosts, page_refresh
from api.health import detectors
from core import page_fetches
from core.batch import collection, dispatch
from core.batch.collection import _collect_batch
from core.batch.specs import BatchResult, BatchSpec, _build_line
from core.fetching.ats import resolvers
from core.fetching.ats.common import UNSUPPORTED, AtsResult, Status
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config

ERROR_LINE = (
    '{"custom_id": "u1", "error": {"code": "invalid_request", '
    '"message": "reasoning.effort minimal is not supported"}, "response": null}'
)


class _Client:
    def __init__(self, text: str):
        self.files = SimpleNamespace(content=self._content)
        self._text = text

    async def _content(self, file_id: str):
        return SimpleNamespace(text=self._text)


def _errors(batch_id: str) -> list[dict]:
    return db.query(
        "SELECT custom_id, error FROM ai_batch_errors WHERE provider_batch_id = %s ORDER BY id",
        (batch_id,),
    )


@pytest.mark.asyncio
async def test_per_request_errors_are_stored_as_the_provider_wrote_them():
    fake = SimpleNamespace(
        id="b-req", status="completed", output_file_id=None, error_file_id="e1", errors=None
    )
    results = {"u1": BatchResult("u1")}
    await _collect_batch(_Client(ERROR_LINE), fake, results)  # type: ignore[arg-type]
    assert results["u1"].error and "minimal is not supported" in results["u1"].error
    stored = _errors("b-req")
    assert len(stored) == 1 and stored[0]["custom_id"] == "u1"
    assert "minimal is not supported" in stored[0]["error"]


HTTP_REFUSED_LINE = (
    '{"custom_id": "u1", "error": null, "response": {"status_code": 400, '
    '"body": {"error": {"message": "Billing hard limit has been reached", '
    '"type": "invalid_request_error"}}}}'
)


@pytest.mark.asyncio
async def test_a_request_refused_over_http_keeps_the_reason_from_its_response_body():
    """The line's top-level error is null; the reason sits in the response.
    On 2026-10-31 all 33,365 such rows were stored as "batch error"."""
    fake = SimpleNamespace(
        id="b-http", status="completed", output_file_id=None, error_file_id="e1", errors=None
    )
    results = {"u1": BatchResult("u1")}
    await _collect_batch(_Client(HTTP_REFUSED_LINE), fake, results)  # type: ignore[arg-type]
    assert results["u1"].error == "400: Billing hard limit has been reached"
    assert [e["error"] for e in _errors("b-http")] == ["400: Billing hard limit has been reached"]


@pytest.mark.asyncio
async def test_a_batch_rejected_before_any_request_ran_keeps_its_reason():
    """No output file, no error file: the reason is on the batch object and
    would otherwise vanish with the collection."""
    fake = SimpleNamespace(
        id="b-whole",
        status="failed",
        output_file_id=None,
        error_file_id=None,
        errors=SimpleNamespace(data=[SimpleNamespace(message="model not eligible for batch")]),
    )
    results = {"u1": BatchResult("u1"), "u2": BatchResult("u2")}
    await _collect_batch(_Client(""), fake, results)  # type: ignore[arg-type]
    assert all("model not eligible" in (r.error or "") for r in results.values())
    assert {e["custom_id"] for e in _errors("b-whole")} == {"u1", "u2"}


@pytest.mark.asyncio
async def test_an_expired_batch_keeps_the_answers_it_returned():
    """An expired batch's output file holds the requests it finished. Those
    are answered; only the request with no line is marked expired."""
    answered = (
        '{"custom_id": "u1", "response": {"status_code": 200, "body": {"output": '
        '[{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}}}'
    )
    fake = SimpleNamespace(
        id="b-expired", status="expired", output_file_id="o1", error_file_id=None, errors=None
    )
    results = {"u1": BatchResult("u1"), "u2": BatchResult("u2")}
    await _collect_batch(_Client(answered), fake, results)  # type: ignore[arg-type]
    assert (results["u1"].text, results["u1"].error) == ("{}", None)
    assert (results["u2"].text, results["u2"].error) == (None, "batch expired")
    assert [e["custom_id"] for e in _errors("b-expired")] == ["u2"]


def _batch(purpose: str, batch_id: str, requests: int, failed: int, minutes_ago: int) -> None:
    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, purpose, model, requests, completed, "
        "failed_count, status, submitted_at) VALUES (%s, %s, 'gpt-5-nano', %s, %s, %s, "
        "'completed', now() - make_interval(mins => %s))",
        (batch_id, purpose, requests, requests - failed, failed, minutes_ago),
    )


def _alerts() -> list[dict]:
    return [a for a in detectors.detect() if a["kind"] == "batch_failed_whole"]


def test_the_alert_names_the_stored_reason_and_resolves_once_the_purpose_recovers():
    _batch("requirements", "b1", 400, 400, 180)
    _batch("requirements", "b2", 400, 400, 120)
    db.execute(
        "INSERT INTO ai_batch_errors (provider_batch_id, custom_id, error) VALUES "
        "('b1', 'u1', 'reasoning.effort minimal is not supported'), "
        "('b2', 'u2', 'reasoning.effort minimal is not supported'), "
        "('b2', 'u3', 'something rarer')"
    )
    (alert,) = _alerts()
    assert alert["subject"] == "requirements"
    assert "minimal is not supported" in alert["message"]
    assert alert["detail"]["reason"] == "reasoning.effort minimal is not supported"

    # A later batch for the same purpose that survived means the cause is
    # fixed, whatever fixed it: the alert stops, inside the window.
    _batch("requirements", "b3", 300, 0, 30)
    assert _alerts() == []

    # A later whole failure reopens it; a partial failure is not a recovery
    # signal for a different purpose.
    _batch("requirements", "b4", 200, 200, 10)
    _batch("mail_classify", "b5", 50, 50, 5)
    assert {a["subject"] for a in _alerts()} == {"requirements", "mail_classify"}


def test_a_paced_host_defers_once_its_hour_is_used(client, admin_headers):
    r = client.put(
        "/v1/admin/config/fetch_host_limits",
        json={"value": {"WWW.Tesla.com ": 2}},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["value"] == {"www.tesla.com": 2}
    assert page_refresh.host_paced("https://www.tesla.com/careers/1") is False
    page_fetches.record("https://www.tesla.com/careers/1", "passed", "scraped")
    page_fetches.record("https://www.tesla.com/careers/2", "failed", "fetch returned nothing")
    assert page_refresh.host_paced("https://www.tesla.com/careers/3") is True
    # Another host is not paced, and a host absent from the map never is.
    assert page_refresh.host_paced("https://jobs.example.com/1") is False

    bad = client.put(
        "/v1/admin/config/fetch_host_limits",
        json={"value": {"www.tesla.com": 0}},
        headers=admin_headers,
    )
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "INVALID_VALUE"


@pytest.mark.asyncio
async def test_a_deferred_fetch_writes_nothing_so_the_next_cycle_retries(monkeypatch):
    write_config("fetch_host_limits", {"slow.example.com": 1})
    page_fetches.record("https://slow.example.com/1", "passed", "scraped")
    fetched: list[str] = []

    async def fetch_page(url):
        fetched.append(url)
        return "page", False

    monkeypatch.setattr(fetching, "fetch_page", fetch_page)
    monkeypatch.setattr(resolvers, "resolve", lambda url: UNSUPPORTED)
    content, closure = await page_refresh.refresh_content("https://slow.example.com/2")
    assert (content, closure) == (None, None) and fetched == []
    assert (
        db.query_one(
            "SELECT count(*) AS n FROM ai_queries WHERE url = 'https://slow.example.com/2'"
        )["n"]
        == 0
    )


@pytest.mark.asyncio
async def test_a_submission_the_provider_refuses_fails_with_its_reason(monkeypatch):
    """Every wave refused: the task's error carries the provider's reason.
    On 2026-10-31 only a log line said "Billing hard limit has been reached"."""
    monkeypatch.setattr(dispatch, "_client", object)

    async def refuse(*args, **kwargs):
        raise RuntimeError("Error code: 400 - Billing hard limit has been reached")

    monkeypatch.setattr(dispatch, "_submit_chunk", refuse)
    with pytest.raises(RuntimeError, match=r"accepted by the provider: .*Billing hard limit"):
        await dispatch.submit_batches([BatchSpec("one", "text")], "gpt-6-luna", "low", 256)


@pytest.mark.asyncio
async def test_an_answer_holding_a_raw_line_separator_is_read_as_one_record():
    """JSON allows U+2028 and U+0085 unescaped in a string, and str.splitlines
    breaks on both, which left the whole finished batch uncollected."""
    text = "Build\u2028Ship\u0085Run"
    body = {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
    line = json.dumps(
        {"custom_id": "u1", "response": {"status_code": 200, "body": body}}, ensure_ascii=False
    )
    fake = SimpleNamespace(
        id="b-sep", status="completed", output_file_id="o1", error_file_id=None, errors=None
    )
    results = {"u1": BatchResult("u1")}
    await _collect_batch(_Client(line + "\n"), fake, results)  # type: ignore[arg-type]
    assert (results["u1"].text, results["u1"].error) == (text, None)


LONG_URL = "https://globalhr.wd5.myworkdayjobs.com/REC_RTX_Ext_Gateway/job/" + "x" * 500


def _answer_line(custom_id: str) -> str:
    body = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}]}
    return json.dumps(
        {"custom_id": custom_id, "error": None, "response": {"status_code": 200, "body": body}}
    )


def test_an_id_over_openais_limit_goes_under_a_hash():
    line = _build_line(BatchSpec(LONG_URL), "m", "low", 10)
    assert line["custom_id"].startswith("h-") and len(line["custom_id"]) <= 512
    assert _build_line(BatchSpec("u1"), "m", "low", 10)["custom_id"] == "u1"


@pytest.mark.asyncio
async def test_a_hashed_line_answers_the_request_it_was_sent_for():
    wire = _build_line(BatchSpec(LONG_URL), "m", "low", 10)["custom_id"]
    fake = SimpleNamespace(
        id="b-long", status="completed", output_file_id="o1", error_file_id=None, errors=None
    )
    results = {LONG_URL: BatchResult(LONG_URL)}
    await _collect_batch(_Client(_answer_line(wire)), fake, results)  # type: ignore[arg-type]
    assert list(results) == [LONG_URL] and results[LONG_URL].text == "ok"


@pytest.mark.asyncio
async def test_a_later_collection_maps_a_hashed_line_through_the_frozen_requests(monkeypatch):
    wire = _build_line(BatchSpec(LONG_URL), "m", "low", 10)["custom_id"]
    monkeypatch.setattr(collection, "submitted_custom_ids", lambda batch_id: ["u1", LONG_URL])
    fake = SimpleNamespace(
        id="b-later", status="completed", output_file_id="o1", error_file_id=None, errors=None
    )
    results: dict = {}
    await _collect_batch(_Client(_answer_line(wire)), fake, results, create_missing=True)  # type: ignore[arg-type]
    assert list(results) == [LONG_URL] and results[LONG_URL].text == "ok"


@pytest.mark.asyncio
async def test_a_refused_posting_read_backs_the_host_off_instead_of_scraping(monkeypatch):
    """On 2026-11-21 Workday answered posting reads 429 from every fleet
    address, and each refusal went on to the browser against the same host."""
    write_config("ingest_host_pace_seconds", {"myworkdayjobs.com": 2})
    fetched: list[str] = []

    async def fetch_page(url):
        fetched.append(url)
        return "page", False

    monkeypatch.setattr(fetching, "fetch_page", fetch_page)
    monkeypatch.setattr(resolvers, "resolve", lambda url: AtsResult(Status.REFUSED))
    hosts.take("myworkdayjobs.com")
    # The read takes the address's slot like a pull (api.hosts.take_read).
    db.execute("UPDATE host_budget SET next_allowed_at = now() - interval '1 second'")
    url = "https://acme.wd5.myworkdayjobs.com/Ext/job/NY/Engineer_1"
    assert await page_refresh.refresh_content(url) == (None, None)
    assert fetched == []
    row = db.query_one(
        "SELECT pace_seconds, refused FROM host_budget WHERE host = 'myworkdayjobs.com' "
        "AND egress_group = %s",
        (hosts.EGRESS_GROUP,),
    )
    assert row["refused"] == 1 and row["pace_seconds"] >= hosts.REFUSED_MIN_SECONDS
