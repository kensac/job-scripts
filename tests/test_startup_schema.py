"""The api and the worker bring the database to this release first.

Both call api.schema.init_schema before anything else touches the database
(the worker after refusing an unusable environment), and a failure there is
the process refusing to start: no later step runs.
"""

from __future__ import annotations

import asyncio

import pytest

from api import app as app_module
from api import worker


class _Stop(Exception):
    pass


def _record(steps: list[str], name: str, *, then: type[Exception] | None = None):
    def run(*_args, **_kwargs) -> None:
        steps.append(name)
        if then:
            raise then(name)

    return run


def _start_api() -> None:
    async def run() -> None:
        async with app_module._lifespan(app_module.app):
            pass

    asyncio.run(run())


def test_the_api_migrates_before_anything_else_touches_the_database(monkeypatch):
    steps: list[str] = []
    monkeypatch.setattr(app_module.schema, "init_schema", _record(steps, "schema"))
    monkeypatch.setattr(app_module.payload_stores, "claim", _record(steps, "claim", then=_Stop))
    with pytest.raises(_Stop):
        _start_api()
    assert steps == ["schema", "claim"]


def test_the_api_does_not_start_when_the_schema_fails(monkeypatch):
    steps: list[str] = []
    monkeypatch.setattr(app_module.schema, "init_schema", _record(steps, "schema", then=_Stop))
    monkeypatch.setattr(app_module.payload_stores, "claim", _record(steps, "claim"))
    with pytest.raises(_Stop):
        _start_api()
    assert steps == ["schema"]


def _start_worker(monkeypatch, steps: list[str]) -> None:
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker.environment, "refuse_unusable", _record(steps, "environment"))
    worker.main()


def test_the_worker_migrates_after_checking_its_environment_and_before_anything_else(
    monkeypatch,
):
    steps: list[str] = []
    monkeypatch.setattr(worker.schema, "init_schema", _record(steps, "schema"))
    monkeypatch.setattr(worker.payload_stores, "claim", _record(steps, "claim", then=_Stop))
    with pytest.raises(_Stop):
        _start_worker(monkeypatch, steps)
    assert steps == ["environment", "schema", "claim"]


def test_the_worker_does_not_start_when_the_schema_fails(monkeypatch):
    steps: list[str] = []
    monkeypatch.setattr(worker.schema, "init_schema", _record(steps, "schema", then=_Stop))
    monkeypatch.setattr(worker.payload_stores, "claim", _record(steps, "claim"))
    with pytest.raises(_Stop):
        _start_worker(monkeypatch, steps)
    assert steps == ["environment", "schema"]
