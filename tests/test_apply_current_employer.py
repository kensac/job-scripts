"""Current and previous employer labels and the roles they name, from real
form labels in the fill ledger (2026-11-29)."""

from __future__ import annotations

import pytest

from api import apply

CURRENT_COMPANY = [
    "Who is your current or previous employer?",
    "Current/Last Company",
    "Current or Most Recent Employer",
    "Current Company",
    "Who is your most recent/current employer?",
    "Work Experience: Current/Previous Employer",
    "Most Recent Employer",
    "Please provide the name of your current (or most recent) company",
    "Where have you most recently worked?",
]
CURRENT_TITLE = [
    "What is your most recent/current job title?",
    "Current job title?",
    "What is your current or previous job title?",
]


@pytest.mark.parametrize("label", CURRENT_COMPANY)
def test_a_label_naming_the_current_employer_asks_for_it(label):
    assert apply.rule_for(label) == "current_company"


@pytest.mark.parametrize("label", CURRENT_TITLE)
def test_a_label_naming_the_current_title_asks_for_it(label):
    assert apply.rule_for(label) == "current_title"


def test_previous_alone_is_the_previous_role():
    assert apply.rule_for("Previous Company") == "previous_company"
    assert apply.rule_for("Previous employer") == "previous_company"
    # "most recently" about company size is not the employer's name.
    assert apply.rule_for("Size of company you have worked for most recently") is None


def test_roles_are_ordered_by_the_current_flag_and_dates_not_list_position():
    """The owner's profile lists THON before Loop; Loop is current."""
    profile = apply.Profile.model_validate(
        {
            "experience": [
                {"company": "THON", "title": "Developer", "start": "May 2025", "end": "May 2026"},
                {"company": "Loop", "title": "Engineer", "start": "July 2026", "current": True},
                {"company": "Vitro", "title": "Intern", "start": "May 2024", "end": "August 2024"},
            ]
        }
    )
    assert apply.profile_value(profile, "current_company") == "Loop"
    assert apply.profile_value(profile, "current_title") == "Engineer"
    assert apply.profile_value(profile, "previous_company") == "THON"
    assert apply.profile_value(profile, "previous_title") == "Developer"


def test_without_a_current_role_the_latest_ended_one_is_current():
    profile = apply.Profile.model_validate(
        {
            "experience": [
                {"company": "Older", "title": "a", "start": "2020-01", "end": "2021-06"},
                {"company": "Newer", "title": "b", "start": "2022-01", "end": "2024-03"},
            ]
        }
    )
    assert apply.profile_value(profile, "current_company") == "Newer"
    assert apply.profile_value(profile, "previous_company") == "Older"
    assert apply.profile_value(apply.Profile(), "current_company") == ""
