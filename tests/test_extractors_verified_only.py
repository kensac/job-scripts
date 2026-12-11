"""Comp and requirements extract only from postings whose closed and
clearance checks both passed: a closed or restricted posting reaches no
board, and nothing reads a number extracted from it. Where the instance does
not apply the clearance check, a restricted posting reaches boards and is
extracted."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tasks.derivations import compensation as comp
from tasks.derivations import requirements
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.batches import make_batch_result
from tests.factories.jobs import make_ready_job
from tests.factories.tasks import make_task


def _refused(task_id, specs):
    return [make_batch_result(task_id, s, error="not run", model="gpt-5-nano") for s in specs]


def _jobs():
    open_id, open_url = make_ready_job(url="https://x.test/open")
    closed_id, closed_url = make_ready_job(url="https://x.test/closed", closed="rejected")
    restricted_id, restricted_url = make_ready_job(
        url="https://x.test/restricted", clearance="rejected"
    )
    unverified_id, unverified_url = make_ready_job(
        url="https://x.test/unverified", closed="", clearance=""
    )
    # src-test has no sources row, which AI_ELIGIBLE_JOB admits; the only
    # thing separating the four is their verdicts.
    assert open_id and closed_id and restricted_id and unverified_id
    return open_url, restricted_url, {closed_url, unverified_url}


@pytest.mark.asyncio
@pytest.mark.parametrize("clearance_applied", [True, False])
async def test_comp_extracts_only_from_verified_open_postings(
    client, user_headers, monkeypatch, set_config, clearance_applied
):
    # Every verified-open posting is a candidate with the demand gate off.
    set_config("compensation_demand_gate_enabled", False)
    set_config("clearance_check_enabled", clearance_applied)
    open_url, restricted_url, others = _jobs()
    asked = []

    async def fake(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return _refused(task_id, specs), SimpleNamespace(model="gpt-5-nano")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", fake)
    task = make_task("extract_comp", status="running")
    await comp.PAY.handle(task, {})
    assert sorted(asked) == sorted([open_url] + ([] if clearance_applied else [restricted_url]))
    assert not (set(asked) & others)


@pytest.mark.asyncio
@pytest.mark.parametrize("clearance_applied", [True, False])
async def test_requirements_extracts_only_from_verified_open_postings(
    client, user_headers, monkeypatch, set_config, clearance_applied
):
    set_config("requirements_extraction_enabled", True)
    set_config("clearance_check_enabled", clearance_applied)
    open_url, restricted_url, others = _jobs()
    asked = []

    async def fake(task_id, shape, specs):
        asked.extend(s.custom_id for s in specs)
        return _refused(task_id, specs), SimpleNamespace(model="gpt-5-nano")

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", fake)
    task = make_task("extract_requirements", status="running")
    await requirements.REQUIREMENTS.handle(task, {})
    assert sorted(asked) == sorted([open_url] + ([] if clearance_applied else [restricted_url]))
    assert not (set(asked) & others)
