"""A declining answer lands on whichever declining option a form offers.

The profile declines self-identification as "Decline to self-identify";
forms word that option "Decline to answer", "I do not want to answer" and
more. The extension's matchOption treats them as one answer (#2089); the
server's pick_option holds the same set.
"""

from __future__ import annotations

import pytest

from api import apply
from api.apply.rules import declines

DECLINING = [
    "Decline to self-identify",
    "Decline to answer",
    "I decline to identify",
    "Prefer not to say",
    "I prefer not to answer",
    "I don't wish to answer",
    "I do not wish to answer",
    "I do not want to answer",
    "I don't want to disclose",
    "Choose not to disclose",
    "I choose not to self-identify",
    "I'd rather not say",
    "Rather not say",
    "Prefer not to disclose",
]

SUBSTANTIVE = [
    "Yes",
    "No",
    "Male",
    "Female",
    "Non-binary",
    "Asian",
    "I am not a protected veteran",
    "I identify as one or more of the classifications of protected veteran",
    "No, I do not have a disability and have not had one in the past",
    "Yes, I have a disability (or previously had a disability)",
    "I am not Hispanic or Latino",
    "Two or more races",
    # Decline the thing asked, not the question: each is a real "No".
    "No, I do not wish to relocate",
    "No, I don't want to receive SMS updates",
    "No, I prefer not to work on site",
    "I would rather not relocate",
    "I do not identify as transgender",
]


@pytest.mark.parametrize("text", DECLINING)
def test_every_declining_wording_declines(text):
    assert declines(text)


@pytest.mark.parametrize("text", SUBSTANTIVE)
def test_a_substantive_answer_never_declines(text):
    assert not declines(text)


@pytest.mark.parametrize("value", DECLINING)
@pytest.mark.parametrize("option", DECLINING)
def test_a_declining_value_takes_the_declining_option_whatever_its_wording(value, option):
    assert apply.pick_option(value, ["Male", "Female", option]) == option


def test_a_declining_value_never_takes_a_substantive_option():
    assert apply.pick_option("I do not want to answer", ["Yes", "No"]) is None
    assert apply.pick_option(apply.DECLINE, ["Male", "Female"]) is None


def test_a_substantive_value_never_takes_a_declining_option():
    options = ["Yes", "No, I don't wish to answer", "No"]
    assert apply.pick_option("No", options) == "No"
    assert apply.pick_option("No", ["Yes", "No, I don't wish to answer"]) is None
    assert apply.pick_option("Asian", ["Asian (prefer not to say more)", "White"]) is None
    assert apply.pick_option("Female", ["Female", "I do not want to answer"]) == "Female"


def test_no_takes_an_option_that_declines_the_thing_asked():
    # A "No" that refuses relocation or texts answers the question; only a
    # refusal to answer is a decline.
    relocate = ["Yes, I am willing to relocate", "No, I do not wish to relocate"]
    assert apply.pick_option("No", relocate) == "No, I do not wish to relocate"
    sms = ["Yes, I want to receive SMS", "No, I don't want to receive SMS updates"]
    assert apply.pick_option("No", sms) == "No, I don't want to receive SMS updates"
    assert (
        apply.pick_option("No", ["Yes", "No, I prefer not to relocate"])
        == "No, I prefer not to relocate"
    )
