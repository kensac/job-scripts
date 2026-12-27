"""refresh_page runs on an event loop it shares with other requests and
fetches, so none of its database calls may run on that loop's thread."""

from __future__ import annotations

import asyncio
import datetime

import pytest

from api import fetching, page_refresh
from core import env
from core.fetching.ats import resolvers
from core.fetching.ats.common import UNSUPPORTED, AtsResult, Status
from core.pool import pool
from tests.config_support import write_config


@pytest.mark.parametrize(
    ("answer", "closure"),
    [
        (AtsResult(Status.GONE), "ats_gone"),
        (AtsResult(Status.OK, "text " * 400, "greenhouse", datetime.date(2026, 8, 12)), None),
        (UNSUPPORTED, None),
    ],
    ids=["gone", "ats_text", "page_empty"],
)
def test_no_statement_runs_on_the_event_loop(monkeypatch, answer, closure):
    write_config("fetch_engine", "static_first")
    write_config("fetch_host_limits", {"custom.example": 5})
    connect = pool.connection

    def off_loop(*args, **kwargs):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return connect(*args, **kwargs)
        raise AssertionError("a database call ran on the event loop")

    async def no_static(url, min_chars):
        return None

    async def no_page(url):
        return None, False

    monkeypatch.setattr(pool, "connection", off_loop)
    monkeypatch.setattr(env, "BROWSER_FETCH", True)
    monkeypatch.setattr(resolvers, "resolve", lambda url: answer)
    monkeypatch.setattr(fetching, "fetch_static", no_static)
    monkeypatch.setattr(fetching, "fetch_page", no_page)

    # gh_jid makes the board lookup read the database too.
    _, signal = asyncio.run(page_refresh.refresh_page("https://custom.example/jobs?gh_jid=1"))
    assert signal == closure
