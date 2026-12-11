"""Labels that mention a place without asking where the person is, from the
fill ledger (2026-11-29)."""

from __future__ import annotations

import pytest

from api.apply.profile import Profile, profile_value
from api.apply.rules import rule_for
from api.routers.apply_routes import suggestions

REMOTE = (
    "If this role offers the option to work from a remote location, do you plan to work remotely?"
)


def test_a_remote_work_question_is_not_the_location_question():
    assert rule_for(REMOTE) == "remote_work"
    # No profile fact answers it, so the rules leave it for the model.
    assert profile_value(Profile(city="Jersey City"), "remote_work") == ""


def test_other_place_mentions_resolve_to_what_they_ask():
    assert (
        rule_for(
            "The posting states this role's location and working model. Are you willing and "
            "able to work under that model?"
        )
        == "willing_onsite"
    )
    assert (
        rule_for(
            "Based on your current impression, how would you rate Plaid's position in AI "
            "compared to other tech companies?"
        )
        is None
    )


@pytest.mark.parametrize(
    "label",
    ["Location", "Current location", "Where are you currently located?", "What is your location?"],
)
def test_where_the_person_is_stays_the_location_question(label):
    assert rule_for(label) == "location"


def test_the_never_fill_list_skips_only_fields_that_are_the_listed_fact(set_config):
    set_config("application_ai_never_fills", "location")
    fields = [
        suggestions.SuggestField(key="remote", label=REMOTE, kind="select", options=["Yes", "No"]),
        suggestions.SuggestField(key="loc", label="Location"),
        suggestions.SuggestField(key="city-search", label="Location (city)"),
    ]
    assert suggestions.never_filled(fields) == ["loc", "city-search"]
