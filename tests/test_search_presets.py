"""Search presets (core.search_presets): applying one writes ordinary
settings, "none" writes only the answer, and a preset's screens follow its
prompt's hash."""

from __future__ import annotations

from api import db, prompt_screens
from core import search_presets
from core.screening import screen
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers

# A preset is never edited in place: an adopter's filter holds the prompt as
# it was, and its screens are found by that prompt's hash.
PINNED = {"software_data_ml": "0afb415e6f73f918", "any_field": "fb8102a7e56bb602"}


def test_every_preset_prompt_is_pinned():
    assert {key: p.prompt_hash for key, p in search_presets.PRESETS.items()} == PINNED


def test_a_presets_screens_follow_its_prompt_and_the_instance_overrides_them(set_config):
    software = search_presets.SOFTWARE_DATA_ML_PRESET
    assert prompt_screens.title()[software.prompt_hash] == "levels_roles_occupations_v1"
    assert prompt_screens.pay()[software.prompt_hash] == "stated_base_under_150k_v1"
    assert search_presets.ANY_FIELD_PRESET.prompt_hash not in prompt_screens.pay()
    set_config("title_screens", {software.prompt_hash: "nontechnical_occupations_v1"})
    assert prompt_screens.title()[software.prompt_hash] == "nontechnical_occupations_v1"
    set_config("pay_screens", {software.prompt_hash: None})
    assert software.prompt_hash not in prompt_screens.pay()


def test_a_presets_title_screen_skips_only_what_its_prompt_rejects():
    """Spot checks against the prompt's own rules: an internship, a
    senior-only title, an hourly role and a listed occupation are skipped; a
    title naming an early level beside a senior one is left to the model."""
    software = search_presets.SOFTWARE_DATA_ML_PRESET.title_screen
    assert software is not None
    for title in (
        "Software Engineering Intern",
        "Senior Software Engineer",
        "Field Service Technician",
        "Registered Nurse",
    ):
        assert screen(software, title=title, source=None).skip, title
    for title in ("Software Engineer II/Senior Software Engineer", "Member of Technical Staff"):
        assert not screen(software, title=title, source=None).skip, title


def test_listing_shows_what_each_preset_sets_and_no_answer(client, user_headers):
    body = client.get("/v1/search-presets", headers=user_headers).json()
    assert body["choice"] is None
    offers = {p["key"]: p for p in body["presets"]}
    assert set(offers) == set(PINNED)
    software = offers["software_data_ml"]
    assert software["prompt_hash"] == PINNED["software_data_ml"]
    assert software["for_you_scope"] == "software_data_ml"
    assert software["pay_screen"] == "stated_base_under_150k_v1"
    assert offers["any_field"]["for_you_scope"] is None


def test_none_records_the_answer_and_writes_nothing_else(client, user_headers):
    applied = client.put("/v1/user/search-preset", json={"preset": "none"}, headers=user_headers)
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["choice"]["preset"] == "none"
    assert body["filter"] is None and body["for_you_scope"] is None
    assert not db.query_one("SELECT 1 FROM user_filters")
    listed = client.get("/v1/search-presets", headers=user_headers).json()
    assert listed["choice"]["preset"] == "none"


def test_applying_writes_a_filter_and_the_for_you_scope_the_person_owns(client, user_headers):
    preset = search_presets.SOFTWARE_DATA_ML_PRESET
    applied = client.put(
        "/v1/user/search-preset", json={"preset": preset.key}, headers=user_headers
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["choice"]["preset"] == preset.key
    assert body["for_you_scope"] == "software_data_ml"
    made = body["filter"]
    assert made["name"] == preset.filter_name and made["enabled"] is True
    assert made["prompt"] == preset.prompt and made["prompt_hash"] == preset.prompt_hash
    settings = client.get("/v1/user/settings", headers=user_headers).json()
    assert settings["for_you_scope"] == "software_data_ml"

    # Ordinary settings: an edit is the person's, and drops the screens.
    edited = client.patch(
        f"/v1/user/filters/{made['id']}",
        json={"prompt": preset.prompt + "\nAlso keep quant roles."},
        headers=user_headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["prompt_hash"] not in prompt_screens.title()
    cleared = client.put("/v1/user/settings", json={"for_you_scope": None}, headers=user_headers)
    assert cleared.json()["for_you_scope"] is None


def test_any_field_leaves_the_for_you_scope_as_it_is(client, user_headers):
    client.put(
        "/v1/user/settings", json={"for_you_scope": "software_data_ml"}, headers=user_headers
    )
    applied = client.put(
        "/v1/user/search-preset", json={"preset": "any_field"}, headers=user_headers
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["for_you_scope"] == "software_data_ml"
    assert applied.json()["filter"]["prompt_hash"] == PINNED["any_field"]


def test_a_person_with_a_filter_on_is_refused_and_nothing_is_written(client, user_headers):
    mine = client.post(
        "/v1/user/filters",
        json={"name": "mine", "prompt": "keep everything", "enabled": True},
        headers=user_headers,
    )
    assert mine.status_code == 200, mine.text
    refused = client.put(
        "/v1/user/search-preset", json={"preset": "software_data_ml"}, headers=user_headers
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "ONE_FILTER"
    assert client.get("/v1/search-presets", headers=user_headers).json()["choice"] is None
    assert client.get("/v1/user/settings", headers=user_headers).json()["for_you_scope"] is None
    assert db.query_one("SELECT count(*) AS n FROM user_filters")["n"] == 1


def test_an_unknown_preset_is_refused(client, user_headers):
    response = client.put(
        "/v1/user/search-preset", json={"preset": "finance"}, headers=user_headers
    )
    assert response.status_code == 422
