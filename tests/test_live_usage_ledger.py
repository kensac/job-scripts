from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from api import db, model_calls, model_choice, page_refresh
from api.ai import access as ai_access
from api.ai import live_calls
from core import pricing
from core.page_fetches import Page
from core.verdicts.checks import JobClosedResponse
from tasks import uploads
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.answers import answer_pointers
from tests.factories.jobs import make_fetch, make_ready_job
from tests.factories.users import make_board_row, user_id_for_subject


@pytest.mark.parametrize("kind", ["explain", "suggest", "improve", "upload"])
@pytest.mark.parametrize("usable", [True, False, "paid_error"])
def test_live_usage_is_recorded_once_with_cache_even_without_usable_output(
    client, user_headers, monkeypatch, kind, usable
):
    uid = user_id_for_subject("test-user")
    cfg = model_choice.AIConfig("openai", "test-key", "user", "gpt-5-nano")
    monkeypatch.setattr(ai_access, "require_config", lambda user: cfg)
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "total_tokens": 1100,
        "cached_tokens": 800,
    }

    async def response(*args, **kwargs):
        if usable == "paid_error":
            raise model_calls.PaidParseError("paid invalid response", usage)
        if usable and kind == "explain":
            return JobClosedResponse(is_closed=False, reason="open"), usage
        parsed = (
            SimpleNamespace(
                improved="remote roles",
                rationale="clearer",
                answers=[],
                is_closed=False,
                reason="open",
                company="Example",
                title="Role",
                locations=[],
                terms=[],
            )
            if usable
            else None
        )
        return parsed, usage

    monkeypatch.setattr(live_calls, "parse", response)
    job_id, _url = make_ready_job()
    make_board_row(uid, job_id)
    if kind == "upload":
        monkeypatch.setattr(uploads, "load_config", lambda user_id: (None, cfg))
        if usable == "paid_error":
            with pytest.raises(model_calls.PaidParseError, match="paid invalid response"):
                asyncio.run(uploads.handle_extract_upload({"job_id": job_id, "user_id": uid}))
        elif usable:
            asyncio.run(uploads.handle_extract_upload({"job_id": job_id, "user_id": uid}))
        else:
            with pytest.raises(RuntimeError, match="no parsed output"):
                asyncio.run(uploads.handle_extract_upload({"job_id": job_id, "user_id": uid}))
        purpose = "extract"
    else:
        if kind == "explain":

            async def fresh(url, **kwargs):
                text = "current posting " * 20
                return Page(make_fetch(url, content=text), text), None

            # The real run_check, which books the call with its verdict.
            monkeypatch.setattr(page_refresh, "refresh_page", fresh)
            path, body, purpose = f"/v1/user/jobs/{job_id}/explain", {"check": "closed"}, "explain"
        elif kind == "suggest":
            path, body, purpose = (
                "/v1/user/apply/suggest",
                {"fields": [{"key": "why", "label": "Why this role?", "kind": "long"}]},
                "application",
            )
        else:
            path, body, purpose = "/v1/ai/improve-prompt", {"prompt": "remote"}, "improve_prompt"
        if usable == "paid_error" and kind == "suggest":
            # The extension's suggestions answer a paid failure with 502,
            # booked, rather than a 500 that loses the form's AI pass.
            result = client.post(path, json=body, headers=user_headers)
            assert result.status_code == 502, result.text
        elif usable == "paid_error":
            with pytest.raises(model_calls.PaidParseError, match="paid invalid response"):
                client.post(path, json=body, headers=user_headers)
        else:
            result = client.post(path, json=body, headers=user_headers)
            assert result.status_code == (200 if usable else 502), result.text
    rows = db.query(
        "SELECT user_id, key_source, purpose, cached_tokens, total_tokens, batched, cost_usd FROM model_calls"
    )
    assert rows == [
        {
            "user_id": uid,
            "key_source": "user",
            "purpose": purpose,
            "cached_tokens": 800,
            "total_tokens": 1100,
            "batched": False,
            "cost_usd": pricing.estimate_cost_usd(cfg.model, 1000, 100, cached_tokens=800),
        }
    ]
    if kind == "explain":
        # The verdict names the call it booked and the page it read, and the
        # page it was asked about rebuilds from that fetch.
        [answer] = [a for a in answer_pointers(_url) if a["check_type"] == "explain:closed"]
        call = db.query_one("SELECT id, duration_ms FROM model_calls")
        assert answer["model_call_id"] == call["id"] and call["duration_ms"] is not None
        assert answer["page_fetch_id"] is not None
        assert answer["rebuilt"] == "current posting " * 20
