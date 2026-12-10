"""What a profile fact may answer: the question's shape decides, not a word in
its label. From the Shield form (Ashby, 2026-12-02) and the fill ledger."""

from __future__ import annotations

import pytest

from api import apply, db
from tests.apply_support import ada_profile
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import user_id_for_subject
from tests.job_board_support import insert_job


@pytest.mark.parametrize(
    "label",
    [
        "If yes, what type of sponsorship?",
        "If other, please provide further details",
        "If you selected international, what location(s)?",
        'If you responded "yes" to the question above, please briefly describe',
        "If so, please describe your experience",
    ],
)
def test_a_follow_up_to_another_answer_takes_no_profile_fact(label):
    assert apply.rule_for(label) is None


@pytest.mark.parametrize(
    ("label", "fact"),
    [
        ("If located in the US, in what city and state do you reside?", "city"),
        ("If you are based in the US, what is your veteran status?", "veteran"),
    ],
)
def test_a_condition_on_the_person_is_still_a_question_about_them(label, fact):
    assert apply.rule_for(label) == fact


@pytest.mark.parametrize(
    "label",
    [
        "Which location are you applying for?",
        "Preferred Work Location",
        "Please select your preferred working location.",
        "What is your location preference?",
        "What is your first location preference?",
        "Which office are you applying to? (select both if appropriate)",
    ],
)
def test_a_choice_among_the_postings_places_is_the_posting_location(label):
    assert apply.rule_for(label) == "posting_location"


@pytest.mark.parametrize("label", ["Location", "What is your location?", "Current location"])
def test_where_the_person_is_is_not_the_posting_location(label):
    assert apply.rule_for(label) == "location"


# The posting places these tests use, as classify_locations stores them.
CLASSIFIED = {
    "Seattle, WA": ("US", "WA", "Seattle"),
    "London, United Kingdom": ("GB", None, "London"),
    "New York, NY (HQ)": ("US", "NY", "New York"),
    "San Francisco": ("US", "CA", "San Francisco"),
    "Toronto": ("CA", None, "Toronto"),
}


def _resolve(client, user_headers, locations, fields):
    assert (
        client.put("/v1/user/profile", json=ada_profile(), headers=user_headers).status_code == 200
    )
    job_id = insert_job("src-shapes", "https://jobs.ashbyhq.com/shield/abc")
    db.execute("UPDATE jobs SET locations = %s WHERE id = %s", (locations, job_id))
    for text, (country, region, city) in CLASSIFIED.items():
        db.execute(
            "INSERT INTO locations (text, country, region, city, places, model) "
            "VALUES (%s, %s, %s, %s, '[]', 'test') ON CONFLICT (text) DO NOTHING",
            (text, country, region, city),
        )
    resolved = apply.resolve(
        user_id_for_subject("test-user"), job_id, [apply.Field_(**f) for f in fields]
    )
    return {r.key: (r.rung, r.value) for r in resolved}


def test_the_postings_place_answers_which_location_nearest_the_person_first(client, user_headers):
    got = _resolve(
        client,
        user_headers,
        ["Seattle, WA", "London, United Kingdom"],
        [
            {
                "key": "which",
                "label": "Which location are you applying for?",
                "kind": "select",
                "options": ["Seattle, WA", "London, United Kingdom", "Remote"],
            },
            {"key": "typed", "label": "Which location are you applying for?", "kind": "text"},
            {
                "key": "offices",
                "label": "Preferred Work Location",
                "kind": "multiselect",
                "options": ["San Diego, CA", "Seattle, WA"],
            },
        ],
    )
    # Ada lives in London: the posting's London comes first where it is offered.
    assert got["which"] == ("profile", "London, United Kingdom")
    assert got["typed"] == ("profile", "London, United Kingdom")
    assert got["offices"] == ("profile", "Seattle, WA")


def test_a_long_box_takes_only_a_fact_that_is_text_itself(client, user_headers):
    got = _resolve(
        client,
        user_headers,
        ["Seattle, WA"],
        [
            {
                "key": "essay",
                "label": "Technical Accomplishments - School/Internships",
                "kind": "long",
            },
            {
                "key": "follow",
                "label": "If you selected international, what location(s)?",
                "kind": "long",
            },
            {"key": "legal", "label": "Legal First Name", "kind": "long"},
            {"key": "school", "label": "Where did you go to University?", "kind": "text"},
        ],
    )
    assert got["essay"] == ("", None)
    assert got["follow"] == ("", None)
    assert got["legal"] == ("profile", "Ada")
    assert got["school"] == ("profile", "Home")


def test_a_question_about_the_posting_is_not_answered_from_where_the_person_lives(
    client, user_headers
):
    got = _resolve(
        client,
        user_headers,
        [],
        [{"key": "which", "label": "Which location are you applying for?", "kind": "text"}],
    )
    # No posting places known: left for the person or the model, not London.
    assert got["which"] == ("", None)


def _places(*texts):
    from api.apply import places

    return [
        places.PostingPlace(t, CLASSIFIED[t][2], CLASSIFIED[t][1] or "", CLASSIFIED[t][0], False)
        for t in texts
    ]


@pytest.mark.parametrize(
    ("posting", "options", "picked"),
    [
        # Ramp, 2026-12-02: the place itself beats an option that mentions it.
        (
            ["New York, NY (HQ)"],
            ["NYC", "Open to relo to NYC", "Open to relo to SF", "Remote - US"],
            "NYC",
        ),
        # Mercor: an office named after its city.
        (
            ["San Francisco"],
            ["San Francisco HQ - 181 Fremont Street", "New York City - 1 World Trade"],
            "San Francisco HQ - 181 Fremont Street",
        ),
        # Baseten: options by country, none naming a city.
        (["San Francisco", "Toronto"], ["United States", "Canada"], "United States"),
        # No option names any of the posting's places or countries.
        (["Seattle, WA"], ["Remote"], None),
    ],
)
def test_an_option_names_a_posting_place_by_city_short_name_or_country(posting, options, picked):
    from api.apply import places

    assert places.pick_place(_places(*posting), options) == picked


def test_places_in_the_persons_state_then_country_come_first():
    from api.apply import places

    ordered = places.nearest_first(_places("Toronto", "San Francisco", "Seattle, WA"), "WA", "US")
    assert [p.text for p in ordered] == ["Seattle, WA", "San Francisco", "Toronto"]
