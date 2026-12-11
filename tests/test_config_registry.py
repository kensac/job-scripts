"""GET /admin/config serves the registry beside the values: type, kind,
section, default, help and choices per key, so the admin page renders any
tunable, files it under a heading and marks it changed without a frontend
entry, and a new key is one entry in its api.config_keys section module."""

from __future__ import annotations

import pytest

from api import db
from api.config import _CONFIG_KEYS_BY_SECTION, CONFIG_KEYS, group_access_allowed
from api.config_keys.access import PUBLIC_LISTS_CREDIT_URL
from api.config_keys.applications import APPLICATION_DRAFT_INSTRUCTIONS
from api.config_keys.boards import BOARD_DEFAULT_COLUMN_LAYOUT
from api.config_keys.fetching import FETCH_HOST_LIMITS
from api.config_types import ConfigKey, Unit
from api.identity import AuthedUser
from api.oauth.provider import connect_allowed
from api.routers.admin.config import tunable
from api.routers.filtering import run_controls
from core.shapes import ONE_PERSON_PER_CYCLE
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config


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
        assert spec["kind"] in {
            "value",
            "text",
            "groups",
            "hosts",
            "columns",
            "json",
            "policy",
        }, key
    assert body["keys"]["fetch_engine"]["choices"] == ["chromium", "static_first"]
    assert body["config"]["resume_pdf_uploads_enabled"] is False
    assert body["keys"]["resume_pdf_uploads_enabled"]["type"] == "bool"
    assert body["keys"]["batch_straggler_hours"] == {
        "type": "int",
        "kind": "value",
        "section": "Health",
        "group": "Alerts",
        "label": "Batch straggling behind its siblings",
        "default": 4,
        "help": CONFIG_KEYS["batch_straggler_hours"].help,
        "choices": [],
        "number_choices": [],
        "unit": "hours",
        "minimum": 1,
        "maximum": None,
        "fleet": False,
        "tier": "advanced",
    }
    assert body["keys"]["ingest_interval_minutes"]["number_choices"] == [
        1,
        2,
        3,
        4,
        5,
        6,
        10,
        12,
        15,
        20,
        30,
        60,
    ]
    assert body["keys"]["verify_new_per_cycle"]["tier"] == "advanced"


def test_every_size_is_advanced_and_the_paid_ones_are_sized_for_one_machine():
    """A size tunes how much work a cycle or a chunk does; its default must
    already be right for one person on one machine, so the basic page never
    shows it. A fleet-sized default (production ran 1,100 to 10,000) would
    spend a fresh instance's first hours draining what nobody asked for."""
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


def test_every_key_has_a_label_a_tier_and_bounds_its_default_meets():
    """What the page shows a person: a name in words rather than the key, a
    tier, a unit the page knows, and bounds that the registered default is
    inside of, since a number box whose default it refuses is a box nobody
    can reset."""
    from typing import get_args

    labels = {}
    for key, spec in CONFIG_KEYS.items():
        assert spec.label.strip() and spec.label != key, (
            f'{key} needs a label: add label="<what an admin calls it, in words>" to its '
            'ConfigKey in api/config_keys/, and unit=, group= and tier="basic" where they '
            "apply (docs/agents/config-registry.md)"
        )
        assert spec.tier in {"basic", "advanced"}, key
        assert spec.unit is None or spec.unit in get_args(Unit), (
            f"{key} has unit={spec.unit!r}; use one of {get_args(Unit)} or none"
        )
        low, high = spec.bounds()
        if isinstance(spec.default, int | float) and not isinstance(spec.default, bool):
            assert low is None or low <= spec.default, key
            assert high is None or spec.default <= high, key
        if low is not None and high is not None:
            assert low <= high, key
        options = spec.options()
        assert not options or spec.default in options, key
        labels.setdefault((spec.section, spec.label), []).append(key)
    assert not {label: keys for label, keys in labels.items() if len(keys) > 1}


def test_the_basic_tier_is_the_handful_most_admins_turn():
    """Spend, the AI pause, who may sign up and connect, the public lists,
    the clearance check and the embedding model are what an admin comes to
    the page for; the rest waits behind the advanced switch."""
    basic = {key for key, spec in CONFIG_KEYS.items() if spec.tier == "basic"}
    assert {
        "weekly_spend_cap_usd",
        "ai_paused",
        "public_job_lists_enabled",
        "clearance_check_enabled",
        "signups_enabled",
        "gmail_connect_groups",
        "embedding_endpoint",
    } <= basic
    assert len(basic) <= 20


def test_a_key_declared_without_metadata_is_still_served():
    """Keys are added by people who have not read this test: one declared
    with only a default, a type and help renders under a readable name, as
    advanced, with no unit and no bounds."""
    bare = ConfigKey[int](
        key="brand_new_thing_hours",
        default=3,
        value_type=int,
        help="Something new.",
        section="Fetching",
    )
    served = tunable(bare.key, bare)
    assert served.label == "Brand new thing hours"
    assert served.tier == "advanced"
    assert served.unit is None
    assert (served.minimum, served.maximum) == (None, None)
    assert served.group is None


def test_a_refused_value_says_why_in_words(client, admin_headers):
    response = client.put(
        "/v1/admin/config/board_refresh_minutes", json={"value": 0}, headers=admin_headers
    )
    assert response.status_code == 400
    message = response.json()["detail"]["message"]
    assert message == "board_refresh_minutes: Input should be greater than 0"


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
    keys = [key for section_keys in _CONFIG_KEYS_BY_SECTION.values() for key in section_keys]
    assert len(keys) == len(set(keys)) == len(CONFIG_KEYS)
    for section, section_keys in _CONFIG_KEYS_BY_SECTION.items():
        assert section_keys
        assert all(spec.section == section for spec in section_keys.values())


def test_the_served_default_is_the_registry_default(client, admin_headers):
    """The page marks a key changed by comparing its value to this; a served
    default that is not the one a read falls back to would mark every
    untouched key changed."""
    body = client.get("/v1/admin/config", headers=admin_headers).json()
    for key, spec in body["keys"].items():
        assert spec["default"] == CONFIG_KEYS[key].default, key


def test_the_served_value_is_the_row_or_else_the_default(client, admin_headers):
    """Nothing writes a row for a default, so the page is served what each
    key reads as: its row where it has one, its registered default where it
    has none, and nothing for a row the registry no longer declares."""
    write_config(PUBLIC_LISTS_CREDIT_URL.key, "https://example.com/credit")
    write_config("a_retired_setting", True)
    config = client.get("/v1/admin/config", headers=admin_headers).json()["config"]
    assert config[PUBLIC_LISTS_CREDIT_URL.key] == "https://example.com/credit"
    assert config[FETCH_HOST_LIMITS.key] == FETCH_HOST_LIMITS.default
    assert "a_retired_setting" not in config


def test_the_default_layout_round_trips_through_admin(client, admin_headers):
    layout = CONFIG_KEYS["board_default_column_layout"].default
    response = client.put(
        "/v1/admin/config/board_default_column_layout",
        headers=admin_headers,
        json={"value": layout},
    )
    assert response.status_code == 200, response.text
    stored = db.query_one(
        "SELECT value FROM app_config WHERE key = %s", (BOARD_DEFAULT_COLUMN_LAYOUT.key,)
    )
    assert stored is not None and stored["value"] == layout


def test_unrestricted_text_can_be_written(client, admin_headers):
    response = client.put(
        "/v1/admin/config/application_draft_instructions",
        headers=admin_headers,
        json={"value": "Use the person's experience."},
    )
    assert response.status_code == 200, response.text
    assert APPLICATION_DRAFT_INSTRUCTIONS.read() == "Use the person's experience."


def test_host_limits_reject_boolean_rates_without_coercion(client, admin_headers):
    response = client.put(
        "/v1/admin/config/fetch_host_limits",
        headers=admin_headers,
        json={"value": {"example.com": True}},
    )
    assert response.status_code == 400, response.text
    assert FETCH_HOST_LIMITS.read() == {}


def test_malformed_stored_group_flags_fail_closed():
    for key in ("gmail_connect_groups", "filter_rejudge_on_change_groups"):
        write_config(key, [{}])
    assert connect_allowed(["jobtracker-admins"]) is False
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
    spec = ConfigKey[dict[str, int]](
        key="named_counters", default={}, value_type=dict[str, int], help="Named counters"
    )
    assert spec.validate({"MixedCase": 2, " spaced ": 3}) == {"MixedCase": 2, " spaced ": 3}


def test_generic_string_list_accepts_empty_strings():
    spec = ConfigKey[list[str]](
        key="text_fragments", default=[], value_type=list[str], help="Text fragments"
    )
    assert spec.validate(["", " "]) == ["", " "]


def test_group_access_refuses_a_non_policy_string_list():
    fragments = ConfigKey[list[str]](
        key="text_fragments", default=["*"], value_type=list[str], help="Text"
    )
    with pytest.raises(ValueError, match="not a group policy"):
        group_access_allowed(fragments, ["jobtracker-admins"])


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
    assert PUBLIC_LISTS_CREDIT_URL.read() == ""


@pytest.mark.parametrize("url", ["https://example.com/", "http://example.com/about", ""])
def test_the_lists_credit_url_takes_an_http_address_or_nothing(client, admin_headers, url):
    response = client.put(
        "/v1/admin/config/public_lists_credit_url", headers=admin_headers, json={"value": url}
    )
    assert response.status_code == 200, response.text
    assert PUBLIC_LISTS_CREDIT_URL.read() == url
