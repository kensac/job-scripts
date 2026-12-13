"""The content backfill's handling of a fetch that raises."""

from __future__ import annotations

import logging

import pytest

from tasks import content
from tests.factories.jobs import make_job
from tests.factories.sources import make_source
from tests.factories.tasks import make_task
from tests.factories.users import make_user, subscribe


@pytest.mark.asyncio
async def test_a_fetch_that_raises_is_logged_with_its_traceback(monkeypatch, caplog):
    source = make_source("bf-src")
    subscribe(make_user(), source)
    make_job(url="https://b.test/bf-raises", source=source)

    async def raises(url, **_):
        raise RuntimeError("scraper fell over")

    monkeypatch.setattr(content.page_refresh, "refresh_content", raises)

    with caplog.at_level(logging.WARNING, logger="tasks.content"):
        await content.handle_fetch_missing_content(make_task("fetch_missing_content"), {})

    [record] = [r for r in caplog.records if "https://b.test/bf-raises" in r.getMessage()]
    assert record.exc_info is not None
    assert isinstance(record.exc_info[1], RuntimeError)
