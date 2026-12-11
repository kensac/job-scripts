"""A stand-in for the OpenAI-compatible client, for tests of the JSON-object
parse path (api.ai.live_calls._parse_json_object) that DeepSeek is served through."""

from __future__ import annotations

from pydantic import BaseModel

from api import model_choice
from api.ai import live_calls
from core.providers import registry

FLASH = "deepseek-v4-flash"


class Reply(BaseModel):
    ok: bool
    note: str = ""


class FakeCompletions:
    """Records what was sent and returns what the caller was told to expect."""

    def __init__(self, content: str, finish_reason: str = "stop"):
        self.content, self.finish_reason, self.sent = content, finish_reason, None

    async def create(self, **kwargs):
        self.sent = kwargs

        class _M:
            content = self.content

        class _C:
            message = _M()
            finish_reason = self.finish_reason

        class _U:
            prompt_tokens = completion_tokens = total_tokens = 10
            prompt_tokens_details = completion_tokens_details = None

        class _R:
            choices = (_C(),)
            usage = _U()

        return _R()


class FakeClient:
    def __init__(self, completions):
        self.chat = type("chat", (), {"completions": completions})()


async def parse_json_object(fake: FakeCompletions, instructions="Extract the fields.", **params):
    """Parse through the JSON-object path with `fake` answering, as
    deepseek-v4-flash on an owner key with `params`."""
    declared = registry.model(FLASH)
    assert declared is not None
    return await live_calls._parse_json_object(
        FakeClient(fake),
        model_choice.AIConfig(
            provider="deepseek", api_key="k", key_source="owner", model=FLASH, params=params
        ),
        instructions,
        "some page text",
        Reply,
        declared,
        30.0,
    )
