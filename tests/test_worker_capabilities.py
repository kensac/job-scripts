"""A worker claims only the kinds whose secrets it holds, while another live
worker holds them (core.needs, api.worker_lifecycle.capabilities)."""

from __future__ import annotations

import pytest

from api import db, worker
from api.worker_lifecycle import capabilities
from core import needs
from core.needs import NEEDS, Need
from tasks import runtime as tasks_runtime
from tasks.registry import DERIVATIONS, HANDLERS
from tests.worker_queue_support import _clear_claim as _clear_claim

MODEL_KINDS = sorted(kind for kind, needed in NEEDS.items() if Need.MODEL in needed)


def test_every_declared_kind_has_a_handler():
    assert set(NEEDS) - set(HANDLERS) == set()


def test_every_derivation_calls_a_model():
    assert all(NEEDS[d.kind] == {Need.MODEL} for d in DERIVATIONS)


def test_what_an_environment_holds():
    assert capabilities.held_in({}, smtp=False) == frozenset()
    assert capabilities.held_in({"OPENAI_API_KEY": " "}, smtp=False) == frozenset()
    assert capabilities.held_in(
        {
            "ANTHROPIC_API_KEY": "sk-a",
            "APP_ENCRYPTION_KEY": "set",
            "GOOGLE_OAUTH_CLIENT_ID": "id",
            "GOOGLE_OAUTH_CLIENT_SECRET": "secret",
        },
        smtp=True,
    ) == frozenset(Need)
    # A Gmail grant refreshes through both halves of the client.
    assert capabilities.held_in({"GOOGLE_OAUTH_CLIENT_ID": "id"}, smtp=False) == frozenset()


def test_a_worker_without_model_keys_leaves_every_model_kind_to_one_with_them():
    lacking = capabilities.unmet(frozenset({Need.CREDENTIALS, Need.GMAIL, Need.SMTP}))
    assert sorted(capabilities.refused_by(lacking, [frozenset(Need)])) == MODEL_KINDS
    assert "ingest_source" not in lacking


def test_a_worker_holding_nothing_runs_only_what_needs_nothing():
    lacking = capabilities.unmet(frozenset())
    refused = capabilities.refused_by(lacking, [frozenset(Need)])
    assert set(refused) == set(NEEDS)
    for kind in (
        "ingest_source",
        "fetch_missing_content",
        "recompute_board",
        "retire_switched_off",
    ):
        assert kind not in refused


def test_a_kind_nobody_can_run_better_is_claimed_as_before():
    """One machine without SMTP still runs its health checks: no other worker
    could mail the alerts either."""
    lacking = capabilities.unmet(frozenset({Need.MODEL, Need.CREDENTIALS}))
    assert "data_health" in lacking
    assert capabilities.refused_by(lacking, []) == []
    assert capabilities.refused_by(lacking, [frozenset({Need.MODEL})]) == []
    assert "data_health" in capabilities.refused_by(lacking, [frozenset({Need.MODEL, Need.SMTP})])


def test_an_undeclared_secret_read_fails_fast():
    with (
        needs.running("ingest_source", frozenset()),
        pytest.raises(needs.UndeclaredNeed, match="ingest_source reads model"),
    ):
        needs.use(Need.MODEL)
    with needs.running("verify_new", NEEDS["verify_new"]):
        needs.use(Need.MODEL)
    # Outside a task (the api, the scheduler) nothing is declared or checked.
    needs.use(Need.SMTP)


@pytest.mark.usefixtures("_clear_claim")
def test_a_worker_without_model_keys_never_claims_a_model_task(monkeypatch):
    """Another live worker on an image older than the report holds whatever
    it was given, so this one leaves the model task to it and takes the
    fetch."""
    monkeypatch.setattr(capabilities, "_held", frozenset({Need.CREDENTIALS}))
    db.execute(
        "INSERT INTO worker_status (name, last_seen) VALUES ('keyed-peer', now()) "
        "ON CONFLICT (name) DO UPDATE SET last_seen = now(), capabilities = NULL"
    )
    model_task = tasks_runtime.enqueue("verify_new", {"cycle": "caps"})
    pull = tasks_runtime.enqueue("fetch_missing_content", {"cycle": "caps"})
    assert model_task is not None and pull is not None

    claimed = worker._claim_task()
    assert claimed is not None and claimed["id"] == pull
    assert worker._claim_task() is None
    assert "verify_new" in worker.excluded_kinds()


@pytest.mark.usefixtures("_clear_claim")
def test_a_lone_worker_without_model_keys_claims_as_before(monkeypatch):
    monkeypatch.setattr(capabilities, "_held", frozenset({Need.CREDENTIALS}))
    db.execute("DELETE FROM worker_status WHERE name <> %s", (worker.WORKER_NAME,))
    model_task = tasks_runtime.enqueue("verify_new", {"cycle": "caps-alone"})
    claimed = worker._claim_task()
    assert claimed is not None and claimed["id"] == model_task


@pytest.mark.usefixtures("_clear_claim")
def test_a_report_from_an_older_release_is_not_trusted(monkeypatch):
    """A peer that reported no model keys and then rolled back to an image
    that writes no report holds whatever that image was given."""
    monkeypatch.setattr(capabilities, "_held", frozenset({Need.CREDENTIALS}))
    db.execute("DELETE FROM worker_status WHERE name <> %s", (worker.WORKER_NAME,))
    db.execute(
        "INSERT INTO worker_status (name, last_seen, release, capabilities, capabilities_release) "
        "VALUES ('peer', now(), 'old', '{credentials}', 'new')"
    )
    assert "verify_new" in capabilities.refused(worker.WORKER_NAME)
    monkeypatch.setattr(capabilities, "_cache", None)
    db.execute("UPDATE worker_status SET release = 'new' WHERE name = 'peer'")
    assert capabilities.refused(worker.WORKER_NAME) == []


def test_the_worker_reports_what_it_holds(monkeypatch):
    monkeypatch.setattr(capabilities, "_held", frozenset({Need.SMTP}))
    worker._report_worker_status()
    row = db.query_one(
        "SELECT capabilities, capabilities_release, release FROM worker_status WHERE name = %s",
        (worker.WORKER_NAME,),
    )
    assert row is not None
    assert row["capabilities"] == ["smtp"]
    assert row["capabilities_release"] == row["release"]
