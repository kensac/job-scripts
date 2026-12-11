"""A task's default follows the provider keys the owner brought.

Boards show only postings whose closed and clearance verdicts passed, and one
verification request writes both. Its sanctioned model is OpenAI's, so an
instance keyed only for another provider showed an empty board with nothing
saying why. These tests pin the four cases: another provider's key alone, an
OpenAI key alone (today's models, unchanged), an administrator's choice (never
re-routed), and no key at all (refused by name, and reported).
"""

from __future__ import annotations

import pytest

from api import db
from api.health.task_models import _detect_task_models
from core import routing
from core.providers import registry
from core.routing import NoEligibleModel
from core.shapes import SHAPES, VERIFY_TASK
from tasks.verification.questions import _submission_model
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories import f as f


@pytest.fixture
def keys(monkeypatch):
    """Hold exactly the named providers' keys, whatever the environment holds."""

    def hold(*names: str) -> None:
        for name, provider in registry.PROVIDERS.items():
            if name in names:
                monkeypatch.setenv(provider.api_key_env, f"{name}-test")
            else:
                monkeypatch.delenv(provider.api_key_env, raising=False)

    return hold


def _choose(purpose: str, model: str) -> None:
    db.execute(
        "INSERT INTO task_model_overrides (purpose, model, reason) VALUES (%s, %s, 'test')",
        (purpose, model),
    )


def _defaults() -> dict[str, str]:
    keyed = routing.keyed_providers()
    return {p: routing.resolve(s, keyed=keyed).model for p, s in SHAPES.items()}


def test_an_anthropic_key_alone_runs_verification_on_anthropic(f, keys):
    keys("anthropic")
    assert _submission_model()[0] == "claude-haiku-5-5"
    defaults = _defaults()
    assert defaults["verify"] == "claude-haiku-5-5"
    for purpose, model in defaults.items():
        assert registry.provider_of(model) == "anthropic", (purpose, model)
    assert _detect_task_models() == []


def test_another_providers_key_alone_runs_it_too(f, keys):
    keys("gemini")
    assert {registry.provider_of(m) for m in _defaults().values()} == {"gemini"}


@pytest.mark.parametrize("held", [("openai",), ("openai", "anthropic")])
def test_an_openai_key_keeps_todays_models(f, keys, held):
    """The live instance holds both keys: nothing it runs by default moves."""
    keys(*held)
    assert _submission_model()[0] == "gpt-6-luna"
    expected = {
        p: s.candidates[0]
        for p, s in SHAPES.items()
        if registry.provider_of(s.candidates[0]) in held
    }
    assert {p: m for p, m in _defaults().items() if p in expected} == expected
    assert _detect_task_models() == []


def test_an_administrators_choice_is_never_rerouted(f, keys):
    _choose("verify", "gpt-6-luna")
    keys("anthropic")
    assert _submission_model()[0] == "gpt-6-luna", "the choice runs as made"
    [finding] = _detect_task_models()
    assert (finding["kind"], finding["subject"], finding["severity"]) == (
        "task_model_unkeyed",
        "verify",
        "critical",
    )
    assert "OPENAI_API_KEY" in finding["message"]

    _choose("verify", "claude-haiku-5-5")
    keys("openai")
    assert _submission_model()[0] == "claude-haiku-5-5"


def test_no_key_at_all_is_refused_by_name_and_reported(f, keys, client, admin_headers):
    keys()
    with pytest.raises(NoEligibleModel) as refused:
        _submission_model()
    for env in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        assert env in str(refused.value)

    found = {a["subject"]: a for a in _detect_task_models()}
    assert set(found) == set(SHAPES)
    assert found["verify"]["severity"] == "critical"
    assert found["comp"]["severity"] == "warning"

    view = client.get(f"/v1/admin/task-models/{VERIFY_TASK.purpose}", headers=admin_headers)
    assert view.status_code == 200, view.text
    assert view.json()["resolved"] is None
    assert "OPENAI_API_KEY" in view.json()["error"]
