import pytest

from api.routers.task_models import _view
from core.shapes import LOCATIONS_TASK
from tests.config_support import write_config
from tests.factories import f as f

pytestmark = pytest.mark.usefixtures("openai_key")


def test_location_budget_allows_multi_place_answers():
    # The old 120-token ceiling truncated every invalid receipt in the
    # seven-day production sample, including strings naming 8+ cities.
    assert LOCATIONS_TASK.max_output_tokens >= 1024


def test_location_budget_setting_reaches_task_pricing():
    write_config("classify_locations_max_output_tokens", 4096)
    assert _view("locations", {}).cost_basis.max_output_tokens == 4096


@pytest.mark.asyncio
async def test_location_budget_reaches_new_batch_submission(f, monkeypatch):
    from tasks.runtime import batching

    write_config("classify_locations_max_output_tokens", 4096)
    sent = []

    async def submit(task_id, specs, model, effort, max_tokens, hook, **_kwargs):
        sent.append(max_tokens)
        return []

    monkeypatch.setattr(batching, "submit_or_collect", submit)
    await batching.run_batched(f.make_task("classify_locations"), LOCATIONS_TASK, [])
    assert sent == [4096]
