"""Resolve form fields against a person's answer bank, profile and drafts."""

from __future__ import annotations

import re
from typing import Any

from api import db
from api.apply import places
from api.apply.fields import Field_, ResolvedField
from api.apply.options import pick_option
from api.apply.profile import (
    CONSENT,
    US_STATES,
    Profile,
    education_date,
    load_profile,
    profile_value,
)
from api.apply.rules import (
    NO,
    YES,
    YESNO_FACTS,
    asks_yes_or_no,
    normalize,
    posting_specific,
    rule_for,
)

_CHOICE_KINDS = ("select", "yesno", "multiselect")

# The facts a long-answer box takes: ones that are text in their own right.
# A box for prose that names a place, a school or a gender asks about it, so
# a label's keyword does not make the fact its answer: "Technical
# Accomplishments - School/Internships" took the school's name and an
# accommodations prompt took "Male" (2026-11-29 to 12-02).
_LONG_FACTS = frozenset(
    {
        "first_name",
        "last_name",
        "full_name",
        "preferred_name",
        "email",
        "phone",
        "linkedin",
        "github",
        "twitter",
        "website",
        "behance",
        "dribbble",
        "referral_source",
    }
)


def resolve(user_id: int, job_id: int | None, fields: list[Field_]) -> list[ResolvedField]:
    """One entry per field: the field as read, the rung that filled it and
    the value, or rung "" and value None when nothing did."""
    profile = load_profile(user_id)
    posting_places = _posting_places(job_id, profile)
    saved_answers_by_label = {
        row["label_norm"]: row
        for row in db.query(
            "SELECT id, label_norm, value FROM application_answer_bank WHERE user_id = %s",
            (user_id,),
        )
    }
    drafts_by_field_key, drafts_by_question = _drafts(user_id, job_id)
    resolved_fields = []
    for form_field in fields:
        normalized_label = normalize(form_field.label)
        rung, value = _stored_answer(
            form_field, normalized_label, profile, saved_answers_by_label, posting_places
        )
        # A consent with one box is that box, whatever it is called. Otherwise
        # a draft for this job outranks every stored answer.
        if (
            rung == "profile"
            and value == CONSENT
            and form_field.kind == "multiselect"
            and len(form_field.options) == 1
        ):
            value = form_field.options[0]
        elif form_field.key in drafts_by_field_key:
            rung, value = "draft", drafts_by_field_key[form_field.key]
        elif normalized_label in drafts_by_question:
            rung, value = "draft", drafts_by_question[normalized_label]
        hint = None
        if value is not None and form_field.kind not in _CHOICE_KINDS:
            # A profile value may list alternatives, and a text box takes the
            # first. A draft or a banked answer is the person's own text, so a
            # "|" in it is part of the answer.
            if rung == "profile":
                value = value.split("|")[0]
            value = value.strip()
        elif value is not None and form_field.options:
            picked = pick_option(value, form_field.options)
            if picked is None:
                # The fact is known but none of the options is recognisably
                # it; the hint goes to the model with the options.
                hint, rung, value = value, "", None
            else:
                value = picked
        resolved_fields.append(
            ResolvedField(**form_field.model_dump(), rung=rung, value=value, hint=hint)
        )
    return resolved_fields


def _drafts(user_id: int, job_id: int | None) -> tuple[dict[str, str], dict[str, str]]:
    """The person's non-empty drafts for this job, by field key and by
    normalised question. A question with no words (`rules.normalize` leaves
    nothing of "*" or of another script) is found by its key alone, or its
    draft would fill every field whose label has none."""
    drafts_by_field_key: dict[str, str] = {}
    drafts_by_question: dict[str, str] = {}
    if job_id is None:
        return drafts_by_field_key, drafts_by_question
    for row in db.query(
        "SELECT key, question, draft FROM application_answers "
        "WHERE user_id = %s AND job_id = %s AND COALESCE(draft, '') <> ''",
        (user_id, job_id),
    ):
        drafts_by_field_key[row["key"]] = row["draft"]
        if question := normalize(row["question"]):
            drafts_by_question[question] = row["draft"]
    return drafts_by_field_key, drafts_by_question


def _posting_places(job_id: int | None, profile: Profile) -> list[places.PostingPlace]:
    """The posting's places, the ones nearest where the person lives first."""
    if job_id is None:
        return []
    state = profile.state.strip()
    region = (
        state.upper()
        if len(state) == 2
        else next((code for code, name in US_STATES.items() if name.lower() == state.lower()), "")
    )
    return places.nearest_first(
        places.posting_places(job_id), region, places.country_code(profile.country)
    )


def _stored_answer(
    form_field: Field_,
    normalized_label: str,
    profile: Profile,
    saved_answers_by_label: dict[str, dict[str, Any]],
    posting_places: list[places.PostingPlace],
) -> tuple[str, str | None]:
    """The rung and value from the resume, a fact the reader named, the
    answer bank, or a fact read from the label, in that order, or ("", None)."""
    # An education entry's dates are the profile's education rows, before
    # the bank (the label "Start date month" is every entry's) and before the
    # model, which guessed July 2026 (the current job's start) for a degree
    # begun in August 2022 (Greenhouse, 2026-11-29).
    education = education_date(profile, form_field.key)
    if education is not None:
        return ("profile", education) if education else ("", None)
    if form_field.kind == "file":
        if profile.default_resume_id and re.search(r"resume|cv\b", normalized_label):
            return "resume", str(profile.default_resume_id)
        return "", None
    if (
        form_field.fact
        and form_field.fact != "resume"
        and (profile_answer := profile_value(profile, form_field.fact))
    ):
        # The reader named the fact from the form's structure, so the field
        # is that fact whatever its label says, and the profile is its
        # current value. A banked answer is an earlier form's copy of it: 6
        # of 22 reported Ashby location fills (2026-09-07 to 2026-11-27)
        # committed State College, New York City or New Jersey from the bank
        # or the model while the profile said Jersey City.
        return "profile", profile_answer
    fact = rule_for(form_field.label)
    if fact == "posting_location":
        # The posting's answer, never a banked one from another posting.
        # Without the posting's places, a list of offices still takes the
        # one where the person lives; a text box asks about the posting and
        # is left for the person or the model.
        if posting_places:
            answer = (
                places.pick_place(posting_places, form_field.options)
                if form_field.options
                else places.place_text(posting_places)
            )
        elif form_field.options:
            answer = pick_option(profile_value(profile, "location"), form_field.options)
        else:
            answer = None
        return ("profile", answer) if answer else ("", None)
    # A yes/no fact goes in a choice, or in a text box whose label is a
    # question a bare yes or no answers, as the word itself.
    typed_yes_no = (
        fact in YESNO_FACTS and form_field.kind == "text" and asks_yes_or_no(form_field.label)
    )
    profile_answer = (
        profile_value(profile, fact)
        if fact
        and (form_field.kind != "yesno" or fact in YESNO_FACTS)
        and (fact not in YESNO_FACTS or form_field.kind in _CHOICE_KINDS or typed_yes_no)
        and (form_field.kind != "long" or fact in _LONG_FACTS)
        # A question about the posting is not one about the person; what
        # pay they ask for is the one such answer the profile holds.
        and (fact == "desired_salary" or not posting_specific(form_field.label))
        else ""
    )
    if typed_yes_no:
        profile_answer = _yes_or_no(profile_answer)
    # An answer about the posting (pay, which location or team) is not
    # carried from an earlier form: a banked "$200,000" filled a junior role
    # paying CAD 65-85k (2026-11-29). Nor is one looked up for a label with
    # no words: every such label would share it.
    banked = (
        None
        if not normalized_label or posting_specific(form_field.label)
        else saved_answers_by_label.get(normalized_label, {}).get("value")
    )
    if banked is not None:
        if profile_answer and _more_specific(profile_answer, banked):
            # "New Jersey, United States" was typed once; the profile says
            # "Jersey City, New Jersey, United States", which says more.
            return "profile", profile_answer
        return "bank", banked
    if profile_answer:
        return "profile", profile_answer
    return "", None


def _yes_or_no(answer: str) -> str:
    """The profile's yes/no answer as the word a form expects, or "" when it
    is not one."""
    if YES.match(answer):
        return "Yes"
    if NO.match(answer):
        return "No"
    return ""


def _more_specific(profile_answer: str, banked: str) -> bool:
    """Whether the profile's answer contains the banked one and says more."""
    first = profile_answer.split("|")[0].strip().lower()
    stored = banked.strip().lower()
    return bool(stored) and stored in first and len(first) > len(stored)
