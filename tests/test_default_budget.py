"""A person in no budgeted group uses the instance's keys under the default
weekly cap, until an administrator sets that default to zero."""

from __future__ import annotations

import pytest

from api import db, model_choice
from api.budget import entitlements
from api.config_keys.access import DEFAULT_WEEKLY_TOKEN_BUDGET
from tasks.ingest import schedule_filter_runs
from tests.auth_support import auth_headers
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config
from tests.factories.sources import make_source
from tests.factories.users import make_filter, make_user, subscribe, user_id_for_subject

DEFAULT = DEFAULT_WEEKLY_TOKEN_BUDGET.key


@pytest.fixture(autouse=True)
def _server_key(monkeypatch):
    """Shared access needs a key on the instance to have any model to offer."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-owner-test")


@pytest.fixture
def ungrouped_headers(client) -> dict:
    """A person in no group, who gets in through open signups."""
    write_config("signups_enabled", True)
    headers = auth_headers("no-group", "nogroup@example.com", [])
    assert client.post("/v1/users/bootstrap", headers=headers).status_code == 200
    return headers


def test_no_group_reaches_the_shared_key_under_the_default_cap():
    assert entitlements.owner_budget([]) == (True, 1_000_000)
    assert entitlements.by_default([])


def test_a_group_without_a_budget_falls_to_the_default():
    write_config(DEFAULT, 250_000)
    assert entitlements.owner_budget(["no-such-budget-group"]) == (True, 250_000)
    assert entitlements.by_default(["no-such-budget-group"])


def test_a_group_budget_replaces_the_default():
    owner, cap = entitlements.owner_budget(["internal-testers"])
    assert owner and cap == 5_000_000
    assert not entitlements.by_default(["internal-testers"])


def test_the_default_runs_the_capped_model_policy():
    allowed = entitlements.owner_allowed_models([])
    assert allowed
    assert set(allowed) <= set(model_choice.owner_models(False))


def test_zero_gives_no_shared_access():
    write_config(DEFAULT, 0)
    assert entitlements.owner_budget([]) == (False, None)
    assert entitlements.owner_allowed_models([]) == []
    assert not entitlements.by_default([])


def test_a_new_account_can_run_ai_without_any_group(client, ungrouped_headers):
    settings = client.get("/v1/user/settings", headers=ungrouped_headers).json()
    assert settings["unavailable_code"] is None
    write_config(DEFAULT, 0)
    settings = client.get("/v1/user/settings", headers=ungrouped_headers).json()
    assert settings["unavailable_code"] == "NO_API_KEY"


def test_the_admin_detail_says_the_cap_is_the_default(client, admin_headers, ungrouped_headers):
    uid = user_id_for_subject("no-group")
    detail = client.get(f"/v1/admin/users/{uid}", headers=admin_headers).json()
    assert detail["budget"]["owner_key"] is True
    assert detail["budget"]["weekly_token_budget"] == 1_000_000
    assert detail["budget"]["by_default"] is True
    assert detail["budget"]["granted_by"] == []


def test_a_missing_row_reads_the_registered_default():
    """The seed never ran: the read is the registered million, as before."""
    db.execute("DELETE FROM app_config WHERE key = %s", (DEFAULT,))
    assert entitlements.owner_budget([]) == (True, 1_000_000)
    assert entitlements.entitled_params() == {"default_weekly_token_budget": 1_000_000}


def test_a_hand_stored_null_is_refused_rather_than_read_as_zero():
    """The callers' old `or 0` read a stored JSON null as zero, closing shared
    access. The typed read refuses the row instead: a save validates a
    nonnegative int, so only a hand edit can store null."""
    db.execute(
        "UPDATE app_config SET value = 'null'::jsonb WHERE key = %s",
        (DEFAULT,),
    )
    with pytest.raises(ValueError):
        entitlements.owner_budget([])
    with pytest.raises(ValueError):
        entitlements.entitled_params()


def test_a_negative_default_is_refused(client, admin_headers):
    response = client.put(f"/v1/admin/config/{DEFAULT}", json={"value": -1}, headers=admin_headers)
    assert response.status_code in (400, 422)


def test_the_default_budget_schedules_an_ungrouped_persons_filter_runs():
    """The scheduler picks whose filters to run by the same grant as the
    Python gate: a person the default lets in has their filter run."""
    uid = make_user(groups=[])
    subscribe(uid, make_source())
    make_filter(uid, enabled=True)

    def scheduled() -> int:
        row = db.query_one(
            "SELECT count(*) AS n FROM tasks WHERE kind = 'run_all_filters' "
            "AND (payload->>'user_id')::int = %s",
            (uid,),
        )
        return row["n"] if row else 0

    write_config(DEFAULT, 0)
    schedule_filter_runs("default-off")
    assert scheduled() == 0
    write_config(DEFAULT, 250_000)
    schedule_filter_runs("default-on")
    assert scheduled() == 1
