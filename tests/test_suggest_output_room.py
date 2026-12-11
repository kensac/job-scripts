"""A long form's suggestions fit in the reply, and a cut reply is booked and
refused rather than answering 500 (Dayforce, 90 fields, 2026-11-29)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import db, model_calls, model_choice
from api.ai import live_calls
from api.routers.apply_routes import suggestions
from tests.apply_support import owner_config
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers


class _FakeMessages:
    def __init__(self, reply):
        self.reply = reply
        self.sent: dict = {}

    async def create(self, **kwargs):
        self.sent = kwargs
        return self.reply


def _anthropic(monkeypatch, reply) -> _FakeMessages:
    messages = _FakeMessages(reply)
    monkeypatch.setattr(
        live_calls, "AsyncAnthropic", lambda **kwargs: SimpleNamespace(messages=messages)
    )
    return messages


def _reply(text: str, stop_reason: str):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        usage=SimpleNamespace(
            input_tokens=900,
            output_tokens=4000,
            cache_read_input_tokens=100,
            cache_creation_input_tokens=0,
        ),
    )


CFG = model_choice.AIConfig("anthropic", "k", "owner", "claude-sonnet-5-5")


@pytest.mark.asyncio
async def test_a_reply_cut_at_the_limit_is_a_paid_failure(monkeypatch):
    _anthropic(monkeypatch, _reply('{"answers":[{"key":"a","answer":"glass knurl', "max_tokens"))
    with pytest.raises(model_calls.PaidParseError) as caught:
        await live_calls._parse_anthropic(CFG, "rules", "input", suggestions.Suggestions, 30)
    assert caught.value.usage["total_tokens"] == 5000


@pytest.mark.asyncio
async def test_a_complete_reply_parses_against_the_enforced_schema(monkeypatch):
    messages = _anthropic(
        monkeypatch, _reply('{"answers":[{"key":"a","answer":"Yes"}]}', "end_turn")
    )
    parsed, usage = await live_calls._parse_anthropic(
        CFG, "rules", "input", suggestions.Suggestions, 30
    )
    assert parsed == suggestions.Suggestions(answers=[{"key": "a", "answer": "Yes"}])
    assert messages.sent["output_config"]["format"]["type"] == "json_schema"
    assert usage["cached_tokens"] == 100


def test_room_grows_with_the_form():
    short = [suggestions.SuggestField(key=f"s{i}", label="x", kind="select") for i in range(80)]
    long = [suggestions.SuggestField(key=f"l{i}", label="x", kind="long") for i in range(10)]
    assert suggestions.output_room(short + long) == 2000 + 80 * 60 + 10 * 500
    cfg = suggestions._with_output_room(CFG, short + long)
    assert cfg.params["max_output_tokens"] == 11800
    # A limit the person set is theirs.
    mine = model_choice.AIConfig(
        "anthropic", "k", "owner", "claude-sonnet-5-5", params={"max_output_tokens": 900}
    )
    assert suggestions._with_output_room(mine, short).params["max_output_tokens"] == 900


def test_a_cut_reply_is_booked_and_refused(client, user_headers, monkeypatch):
    async def cut(cfg, instructions, input_text, model, timeout=120.0):
        raise model_calls.PaidParseError(
            "stopped at the output limit",
            {"prompt_tokens": 900, "completion_tokens": 4000, "total_tokens": 4900},
        )

    monkeypatch.setattr(live_calls, "parse", cut)
    monkeypatch.setattr(
        "api.budget.entitlements.resolve_ai_config", lambda uid, ent: owner_config()
    )
    res = client.post(
        "/v1/user/apply/suggest",
        json={"fields": [{"key": "a", "label": "Tell us about yourself", "kind": "long"}]},
        headers=user_headers,
    )
    assert res.status_code == 502, res.text
    assert res.json()["detail"]["code"] == "NO_ANSWER"
    booked = db.query_one("SELECT sum(total_tokens) AS t FROM model_calls")
    assert booked["t"] == 4900
