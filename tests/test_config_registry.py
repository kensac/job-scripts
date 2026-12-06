"""GET /admin/config serves the registry beside the values: type, kind,
section, default, help and choices per key, so the admin page renders any
tunable, files it under a heading and marks it changed without a frontend
entry, and a new key is one entry in its api.config_keys section module."""

from __future__ import annotations

import pytest

from api import db
from api.config import CONFIG_KEYS


def test_every_key_is_served_with_its_type_help_and_choices(client, admin_headers, set_config):
    # Fleet mode serves every key; tests/test_fleet_mode.py covers the rest.
    set_config("fleet_mode", "on")
    body = client.get("/v1/admin/config", headers=admin_headers).json()
    assert set(body["keys"]) == set(CONFIG_KEYS)
    for key, spec in body["keys"].items():
        assert spec["type"] in {"bool", "int", "str", "list", "dict"}, key
        assert spec["help"].strip(), key
        # A key with no section lands in a "General" bucket the page shows
        # last; a key naming a section nobody else names makes a heading of
        # one, so the set is asserted whole rather than per key.
        assert spec["section"].strip(), key
        assert spec["kind"] in {"value", "text", "groups", "hosts", "columns", "json"}, key
    assert body["keys"]["fetch_engine"]["choices"] == ["chromium", "static_first"]
    assert body["config"]["resume_pdf_uploads_enabled"] is False
    assert body["keys"]["resume_pdf_uploads_enabled"]["type"] == "bool"
    assert body["keys"]["batch_straggler_hours"] == {
        "type": "int",
        "kind": "value",
        "section": "Health",
        "default": 4,
        "help": CONFIG_KEYS["batch_straggler_hours"].help,
        "choices": [],
        "fleet": False,
        "tier": "basic",
    }
    assert body["keys"]["verify_new_per_cycle"]["tier"] == "advanced"


def test_every_size_is_advanced_and_the_paid_ones_are_sized_for_one_machine():
    """A size tunes how much work a cycle or a chunk does; its default must
    already be right for one person on one machine, so the basic page never
    shows it. A fleet-sized default (production ran 1,100 to 10,000) would
    spend a fresh instance's first hours draining what nobody asked for."""
    from core.shapes import ONE_PERSON_PER_CYCLE

    sizes = {key for key in CONFIG_KEYS if key.endswith("_per_cycle")} | {
        "embedding_batch",
        "filter_chunk_size",
        "filter_batch_chunk_size",
        "classify_locations_max_output_tokens",
    }
    assert {"verify_new_per_cycle", "comp_extract_per_cycle"} <= sizes
    assert {key for key in sizes if CONFIG_KEYS[key].tier != "advanced"} == set()
    paid = (
        "verify_new_per_cycle",
        "classify_locations_per_cycle",
        "comp_extract_per_cycle",
        "requirements_extract_per_cycle",
        "mail_classify_per_cycle",
    )
    assert {key: CONFIG_KEYS[key].default for key in paid} == dict.fromkeys(
        paid, ONE_PERSON_PER_CYCLE
    )


def test_spend_routing_and_provider_billing_are_advanced():
    """The spend controls a person sees are the weekly dollar cap and the AI
    pause; how spend is routed and what the provider's billing says sit
    behind them."""
    advanced = {
        "model_fallback_chains",
        "verdict_model_equivalence",
        "verification_volume_gate",
        "managed_board_cache_writes_enabled",
        "verify_near_copy_reuse",
        "verify_answers_board_questions",
        "provider_prepaid_credits",
        "provider_balance_alert_usd",
        "provider_runway_alert_days",
    }
    assert {key for key in advanced if CONFIG_KEYS[key].tier != "advanced"} == set()
    assert CONFIG_KEYS["ai_paused"].tier == "basic"


def test_every_key_is_filed_under_a_named_section():
    """A new key with no section would otherwise appear in General, which is
    a heading that says nothing about what the value does."""
    sections = {spec.section for spec in CONFIG_KEYS.values()}
    assert sections == {
        "Access",
        "Applications",
        "Boards",
        "Catalog",
        "Embeddings",
        "Extension",
        "Fetching",
        "Fleet",
        "Health",
        "Instance",
        "Mail",
    }
    assert not [k for k, s in CONFIG_KEYS.items() if s.section == "General"]


def test_section_registries_have_distinct_keys_and_matching_sections():
    from api.config import _CONFIG_KEYS_BY_SECTION

    keys = [key for section_keys in _CONFIG_KEYS_BY_SECTION.values() for key in section_keys]
    assert len(keys) == len(set(keys)) == len(CONFIG_KEYS)
    for section, section_keys in _CONFIG_KEYS_BY_SECTION.items():
        assert section_keys
        assert all(spec.section == section for spec in section_keys.values())


def test_the_served_default_is_the_registry_default(client, admin_headers):
    """The page marks a key changed by comparing its value to this; a served
    default that is not the seed would mark every untouched key changed."""
    body = client.get("/v1/admin/config", headers=admin_headers).json()
    for key, spec in body["keys"].items():
        assert spec["default"] == CONFIG_KEYS[key].default, key


def test_every_seeded_key_is_in_the_registry_and_the_reverse():
    seeded = {key for key, _ in db._APP_CONFIG_SEED}
    assert seeded == set(CONFIG_KEYS)


def test_seeded_layout_round_trips_through_admin(client, admin_headers):
    layout = db.get_config("board_default_column_layout")
    response = client.put(
        "/v1/admin/config/board_default_column_layout",
        headers=admin_headers,
        json={"value": layout},
    )
    assert response.status_code == 200, response.text
    assert db.get_config("board_default_column_layout") == layout


def test_unrestricted_text_can_be_written(client, admin_headers):
    response = client.put(
        "/v1/admin/config/application_draft_instructions",
        headers=admin_headers,
        json={"value": "Use the person's experience."},
    )
    assert response.status_code == 200, response.text
    assert db.get_config("application_draft_instructions") == "Use the person's experience."


def test_host_limits_reject_boolean_rates_without_coercion(client, admin_headers):
    response = client.put(
        "/v1/admin/config/fetch_host_limits",
        headers=admin_headers,
        json={"value": {"example.com": True}},
    )
    assert response.status_code == 400, response.text
    assert db.get_config("fetch_host_limits") == {}


def test_malformed_stored_group_flags_fail_closed():
    from api import oauth
    from api.auth import AuthedUser
    from api.routers.filtering import run_controls

    for key in ("gmail_connect_groups", "filter_rejudge_on_change_groups"):
        db.execute("UPDATE app_config SET value = %s WHERE key = %s", (db.jsonb([{}]), key))
    assert oauth.connect_allowed(["jobtracker-admins"]) is False
    assert (
        run_controls._rejudge_on_change(
            AuthedUser(
                id=1,
                sub="test",
                name="Test",
                email="test@example.com",
                groups=["jobtracker-admins"],
            )
        )
        is False
    )


def test_generic_mapping_preserves_case_and_whitespace():
    from api.config import ConfigKey

    spec = ConfigKey(default={}, value_type=dict[str, int], help="Named counters")
    assert spec.validate({"MixedCase": 2, " spaced ": 3}) == {"MixedCase": 2, " spaced ": 3}


def test_generic_string_list_accepts_empty_strings():
    from api.config import ConfigKey

    spec = ConfigKey(default=[], value_type=list[str], help="Text fragments")
    assert spec.validate(["", " "]) == ["", " "]


def test_group_access_refuses_a_non_policy_string_list(monkeypatch):
    import pytest

    from api.config import CONFIG_KEYS, ConfigKey, group_access_allowed

    monkeypatch.setitem(
        CONFIG_KEYS, "text_fragments", ConfigKey(default=[], value_type=list[str], help="Text")
    )
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (%s, %s)",
        ("text_fragments", db.jsonb(["*"])),
    )
    with pytest.raises(ValueError, match="not a group policy"):
        group_access_allowed("text_fragments", ["jobtracker-admins"])


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "data:text/html,x", "/", "example.com", "ftp://example.com"]
)
def test_the_lists_credit_url_refuses_anything_but_an_absolute_http_address(
    client, admin_headers, url
):
    response = client.put(
        "/v1/admin/config/public_lists_credit_url", headers=admin_headers, json={"value": url}
    )
    assert response.status_code == 400, response.text
    assert db.get_config("public_lists_credit_url") == ""


@pytest.mark.parametrize("url", ["https://example.com/", "http://example.com/about", ""])
def test_the_lists_credit_url_takes_an_http_address_or_nothing(client, admin_headers, url):
    response = client.put(
        "/v1/admin/config/public_lists_credit_url", headers=admin_headers, json={"value": url}
    )
    assert response.status_code == 200, response.text
    assert db.get_config("public_lists_credit_url") == url
