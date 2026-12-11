from concurrent.futures import ThreadPoolExecutor

import pytest

from api import db
from api.config_keys.boards import MANAGED_BOARD_CACHE_WRITES_ENABLED
from api.config_keys.fetching import FETCH_RETRY_AFTER_HOURS
from api.identity import AuthedUser
from api.routers.admin.config import ConfigPut, put_config
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import make_user, user_id_for_subject


def test_config_history_records_actual_changes_and_actor(client, admin_headers):
    path = "/v1/admin/config/managed_board_cache_writes_enabled"
    assert client.put(path, json={"value": False}, headers=admin_headers).status_code == 200
    assert client.put(path, json={"value": False}, headers=admin_headers).status_code == 200
    assert client.put(path, json={"value": True}, headers=admin_headers).status_code == 200
    response = client.get("/v1/admin/config/history", headers=admin_headers)
    assert response.status_code == 200
    rows = response.json()["items"]
    # Newest first. The first save was over no row: the key read as its
    # registered default, and nothing was stored before it.
    assert [(r["old_value"], r["new_value"], r["old_value_present"]) for r in rows] == [
        (False, True, True),
        (None, False, False),
    ]
    admin = user_id_for_subject("test-admin")
    assert all(r["actor_user_id"] == admin for r in rows)
    assert all("email" not in r and "name" not in r for r in rows)
    assert response.json()["next_before_id"] is None


def test_config_history_missing_previous_row_is_explicit(client, admin_headers):
    response = client.put(
        "/v1/admin/config/managed_board_cache_writes_enabled",
        json={"value": True},
        headers=admin_headers,
    )
    assert response.status_code == 200
    row = client.get("/v1/admin/config/history", headers=admin_headers).json()["items"][0]
    assert row["old_value"] is None
    assert row["old_value_present"] is False
    assert row["new_value"] is True


def test_invalid_config_writes_do_not_append(client, admin_headers):
    for key, value in [
        ("managed_board_cache_writes_enabled", "false"),
        ("unknown_secret", "secret"),
    ]:
        response = client.put(
            f"/v1/admin/config/{key}", json={"value": value}, headers=admin_headers
        )
        assert response.status_code == 400
    assert client.get("/v1/admin/config/history", headers=admin_headers).json()["items"] == []


def test_history_pagination_and_key_filter(client, admin_headers):
    for key, value in [
        ("managed_board_cache_writes_enabled", False),
        ("signups_enabled", False),
        ("managed_board_cache_writes_enabled", True),
    ]:
        assert (
            client.put(
                f"/v1/admin/config/{key}", json={"value": value}, headers=admin_headers
            ).status_code
            == 200
        )
    first = client.get(
        "/v1/admin/config/history?key=managed_board_cache_writes_enabled&limit=1",
        headers=admin_headers,
    ).json()
    assert first["items"][0]["new_value"] is True
    second = client.get(
        f"/v1/admin/config/history?key=managed_board_cache_writes_enabled&limit=1&before_id={first['next_before_id']}",
        headers=admin_headers,
    ).json()
    assert second["items"][0]["new_value"] is False
    assert second["next_before_id"] is None


def test_history_and_scopes_are_admin_only(client, user_headers):
    for path in ("history", "filter-scopes"):
        assert client.get(f"/v1/admin/config/{path}", headers=user_headers).status_code == 403


def test_config_and_history_roll_back_together(monkeypatch):
    user_id = make_user()
    actor = AuthedUser(user_id, "actor", "", "", ["jobtracker-admins"])
    original = db.execute

    def fail_projection(sql, params=None):
        if sql.startswith("INSERT INTO app_config ("):
            raise RuntimeError("projection unavailable")
        return original(sql, params)

    monkeypatch.setattr(db, "execute", fail_projection)
    with pytest.raises(RuntimeError, match="projection unavailable"):
        put_config(MANAGED_BOARD_CACHE_WRITES_ENABLED.key, ConfigPut(value=False), actor)
    assert MANAGED_BOARD_CACHE_WRITES_ENABLED.read() is True
    assert db.query("SELECT id FROM app_config_changes") == []


def test_concurrent_saves_keep_a_serial_predecessor_chain():
    actor = AuthedUser(make_user(), "actor", "", "", ["jobtracker-admins"])
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(
            executor.map(
                lambda v: put_config(FETCH_RETRY_AFTER_HOURS.key, ConfigPut(value=v), actor),
                [17, 19],
            )
        )
    rows = db.query(
        "SELECT old_value, new_value, old_value_present FROM app_config_changes ORDER BY id"
    )
    assert len(rows) == 2
    assert (rows[0]["old_value"], rows[0]["old_value_present"]) == (None, False)
    assert (rows[1]["old_value"], rows[1]["old_value_present"]) == (rows[0]["new_value"], True)
    assert FETCH_RETRY_AFTER_HOURS.read() == rows[1]["new_value"]


def test_filter_scope_options_are_named_scoped_and_revision_bound(client, admin_headers):
    first, second = make_user(), make_user()
    for user_id in (first, second):
        db.execute(
            "INSERT INTO user_filters (user_id, name, prompt, prompt_hash, enabled) "
            "VALUES (%s, 'Personal choice', 'private prompt', 'shared-hash', false)",
            (user_id,),
        )
    db.execute(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model, published, revision) "
        "VALUES ('tech', 'Tech early career', %s, 'private prompt', 'shared-hash', 'test', false, 3)",
        (first,),
    )
    response = client.get(f"/v1/admin/config/filter-scopes?user={first}", headers=admin_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["scopes"]) == 2
    assert {s["kind"] for s in body["scopes"]} == {"managed_board", "personal_filter"}
    assert {s["user_id"] for s in body["scopes"]} == {first}
    assert {s["revision"] for s in body["scopes"]} == {3, None}
    assert all(s["active"] is False and s["prompt_hash"] == "shared-hash" for s in body["scopes"])
    assert "private prompt" not in response.text
    assert body["title_recipes"] == [
        "internship_v1",
        "new_grad_v1",
        "aero_major_v1",
        "nontechnical_occupations_v1",
        "occupation_words_v1",
        "levels_occupations_v1",
        "levels_roles_occupations_v1",
        "finance_new_grad_v1",
        "finance_new_grad_v2",
        "finance_experienced_v1",
        "finance_experienced_v2",
        "finance_experienced_v3",
        "software_title_v1",
        "technical_title_v1",
    ]
    assert body["filters"] == {"user": [str(first)]}
