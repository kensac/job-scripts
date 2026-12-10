"""The advanced Diagnostics area and opt-in warming.

The routes that explain how a number was reached carry the Diagnostics tag
in the schema, which is how the web app files them under one heading; the
day-to-day admin routes do not. The heavy admin pages warm at start only when
the host asks for it."""

from __future__ import annotations

import asyncio

from api import app as app_module

DIAGNOSTICS = {
    "/v1/admin/data-flow",
    "/v1/admin/review-gates/report",
    "/v1/admin/jobs",
    "/v1/admin/jobs/catalog",
    "/v1/admin/jobs/responses",
    "/v1/admin/jobs/timeline",
    "/v1/admin/jobs/path",
    "/v1/admin/options",
    "/v1/admin/stats",
    "/v1/admin/mail/consistency",
    "/v1/admin/filter-insights/groups",
    "/v1/admin/filter-insights/phrasings",
    "/v1/admin/filter-insights/rejection-reasons",
    "/v1/admin/host-budgets",
}


def test_the_diagnostics_routes_and_only_they_carry_the_tag():
    schema = app_module.app.openapi()
    tagged = {
        path
        for path, operations in schema["paths"].items()
        for operation in operations.values()
        if "Diagnostics" in operation.get("tags", [])
    }
    assert tagged == DIAGNOSTICS
    # What stays on the admin home is not filed away with them.
    for path in ("/v1/admin/overview", "/v1/admin/tasks", "/v1/admin/queries"):
        for operation in schema["paths"][path].values():
            assert "Diagnostics" not in operation.get("tags", []), path


def _start(monkeypatch) -> list[bool]:
    """The api's startup, with what it does besides warming stubbed out:
    True for the admin pages warmed, False for the presets' coverage."""
    warmed: list[bool] = []
    monkeypatch.setattr(app_module, "_warm_admin_pages", lambda: warmed.append(True))
    monkeypatch.setattr(app_module.schema, "init_schema", lambda: None)
    monkeypatch.setattr(app_module.metrics, "serve", lambda: None)
    monkeypatch.setattr(app_module.telemetry, "init", lambda *args, **kwargs: None)
    monkeypatch.setattr(app_module.telemetry, "shutdown", lambda: None)
    from api.routers.filtering import presets

    monkeypatch.setattr(presets, "warm_coverage", lambda: warmed.append(False))

    async def run() -> None:
        async with app_module._lifespan(app_module.app):
            pass

    asyncio.run(run())
    return warmed


def test_admin_pages_are_not_warmed_at_start_by_default(monkeypatch):
    monkeypatch.delenv("JOBTRACKER_WARM_ADMIN_PAGES", raising=False)
    # The presets' coverage (False) is every person's, so it warms anyway.
    assert _start(monkeypatch) == [False]


def test_a_host_that_asks_for_warming_gets_it(monkeypatch):
    monkeypatch.setenv("JOBTRACKER_WARM_ADMIN_PAGES", "1")
    assert _start(monkeypatch) == [True, False]
