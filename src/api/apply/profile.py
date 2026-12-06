"""A person's application facts and values derived from them."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from api import time_zone, user_settings

DECLINE = "Decline to self-identify"


class Experience(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    start: str | None = Field(default=None, max_length=20)
    end: str | None = Field(default=None, max_length=20)
    current: bool = False
    description: str | None = Field(default=None, max_length=4000)


class Education(BaseModel):
    school: str = Field(min_length=1, max_length=200)
    degree: str | None = Field(default=None, max_length=120)
    field: str | None = Field(default=None, max_length=120)
    start: str | None = Field(default=None, max_length=20)
    end: str | None = Field(default=None, max_length=20)
    gpa: str | None = Field(default=None, max_length=10)


class Profile(BaseModel):
    """Every fact a form asks that is not a question about the job. Blank
    means unknown, and an unknown fact leaves its field blank rather than
    guessing. EEO answers default to declining."""

    first_name: str = Field(default="", max_length=100)
    middle_name: str = Field(default="", max_length=100)
    last_name: str = Field(default="", max_length=100)
    preferred_name: str = Field(default="", max_length=100)
    pronouns: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=40)
    # "Mobile", "Home", "Work": the phone type pickers on the older ATSs.
    phone_type: str = Field(default="Mobile", max_length=20)
    # YYYY-MM-DD; asked by government and enterprise forms, never required
    # here. The engine formats it by the field's name.
    birthday: str = Field(default="", max_length=10)
    address: str = Field(default="", max_length=200)
    address_2: str = Field(default="", max_length=200)
    address_3: str = Field(default="", max_length=200)
    city: str = Field(default="", max_length=100)
    state: str = Field(default="", max_length=100)
    postal_code: str = Field(default="", max_length=20)
    country: str = Field(default="", max_length=100)
    linkedin: str = Field(default="", max_length=300)
    github: str = Field(default="", max_length=300)
    website: str = Field(default="", max_length=300)
    twitter: str = Field(default="", max_length=300)
    behance: str = Field(default="", max_length=300)
    dribbble: str = Field(default="", max_length=300)
    # Free text: "U.S. citizen", "F-1 OPT", "H-1B"; forms ask it beside
    # authorisation and sponsorship.
    visa_status: str = Field(default="", max_length=120)
    # "How did you hear about us?": one answer for every form.
    referral_source: str = Field(default="", max_length=120)
    work_authorized: Literal["", "yes", "no"] = ""
    needs_sponsorship: Literal["", "yes", "no"] = ""
    # The two yes/no questions every posting asks in its own words.
    willing_to_relocate: Literal["", "yes", "no"] = ""
    willing_onsite: Literal["", "yes", "no"] = ""
    # Anything else the model should know when it answers a question the
    # rules cannot: "always willing to relocate; any number of days in an
    # office". Free text, the person's own words.
    notes: str = Field(default="", max_length=2000)
    years_experience: str = Field(default="", max_length=10)
    desired_salary: str = Field(default="", max_length=60)
    start_date: str = Field(default="", max_length=100)
    gender: str = Field(default=DECLINE, max_length=80)
    ethnicity: str = Field(default=DECLINE, max_length=80)
    hispanic: str = Field(default=DECLINE, max_length=80)
    veteran: str = Field(default=DECLINE, max_length=80)
    disability: str = Field(default=DECLINE, max_length=80)
    default_resume_id: int | None = None
    experience: list[Experience] = Field(default_factory=list, max_length=30)
    education: list[Education] = Field(default_factory=list, max_length=10)

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name) if p)

    @property
    def location(self) -> str:
        full = ", ".join(p for p in (self.city, self.state, self.country) if p)
        return " | ".join(p for p in (full, self.city, self.state) if p)


# Choices belong to the source form, not a fixed-size vocabulary. Keep the
# complete list in both request paths so a valid answer cannot be cut off.
ApplicationOptions = list[str]
CONSENT = "Yes | I agree | I accept | I acknowledge | I consent | I confirm | I certify"


def _preferred_name(profile: Profile) -> str:
    # A preferred name that is the first name is no preferred name: Workday
    # ticked "I have a preferred name" and filled it (2026-09-08).
    pref = profile.preferred_name.strip()
    return "" if pref.lower() == profile.first_name.strip().lower() else pref


def _state_value(profile: Profile) -> str:
    # A state box may list abbreviations or full names; offer both, whichever
    # the profile holds (Paylocity's state list holds only the codes).
    state = profile.state.strip()
    if not state:
        return ""
    full = US_STATES.get(state.upper())
    if full and full.lower() != state.lower():
        return f"{state} | {full}"
    code = next((code for code, name in US_STATES.items() if name.lower() == state.lower()), "")
    return f"{state} | {code}" if code else state


def _month_index(text: str | None) -> int:
    """A profile date as year * 12 + month, for ordering; 0 when unreadable."""
    year = date_part(text, "year")
    if not year:
        return 0
    month = date_part(text, "month")
    return int(year) * 12 + (_MONTHS.index(month.lower()) if month else 0)


def _by_recency(profile: Profile) -> list[Experience]:
    """The roles, current ones first, then by end date and start date, most
    recent first. The list's own order is not a contract: a person adds rows
    in any order."""
    return sorted(
        profile.experience,
        key=lambda e: (e.current, _month_index(e.end), _month_index(e.start)),
        reverse=True,
    )


def _experience_fact(profile: Profile, previous: bool, attr: str) -> str:
    """The current role's attribute, or the most recent role that is not
    current when `previous`."""
    roles = _by_recency(profile)
    if previous:
        current = roles[0] if roles and roles[0].current else None
        roles = [r for r in roles if r is not current][:1] if current else roles[1:2]
    return getattr(roles[0], attr) if roles else ""


def _education_fact(profile: Profile, attr: str) -> str:
    if not profile.education:
        return ""
    return getattr(profile.education[0], attr) or ""


_STATIC_FACTS: dict[str, str] = {
    "consent": CONSENT,
    "decline": DECLINE,
    "yes": "Yes",
    "no": "No",
    # A flow step in a config-driven reader (a begin or save button, a wait)
    # carries no value; the engine runs it at its place in the order.
    "step": "",
}

_DERIVED_FACTS: dict[str, Callable[[Profile], str]] = {
    "experience": lambda p: f"{len(p.experience)} entries" if p.experience else "",
    "education": lambda p: f"{len(p.education)} entries" if p.education else "",
    "preferred_name": _preferred_name,
    # The phone's country picker: the person's country.
    "phone_country": lambda p: p.country,
    # The instance's day (api.time_zone), the one the board dates the
    # application with.
    "today": lambda _p: time_zone.today().isoformat(),
    "phone_digits": lambda p: re.sub(r"\D", "", p.phone),
    "full_name": lambda p: p.full_name,
    "location": lambda p: p.location,
    "state": _state_value,
    "current_company": lambda p: _experience_fact(p, False, "company"),
    "current_title": lambda p: _experience_fact(p, False, "title"),
    "previous_company": lambda p: _experience_fact(p, True, "company"),
    "previous_title": lambda p: _experience_fact(p, True, "title"),
    "school": lambda p: _education_fact(p, "school"),
    "degree": lambda p: _education_fact(p, "degree"),
    "field_of_study": lambda p: _education_fact(p, "field"),
    "gpa": lambda p: _education_fact(p, "gpa"),
    "graduation": lambda p: _education_fact(p, "end"),
}


_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)


def date_part(text: str | None, part: str) -> str:
    """The month name or the four-digit year in a profile date as people
    write it ("August 2022", "Aug 2022", "2022-08", "08/2022"), "" when it
    does not say."""
    if not text:
        return ""
    low = text.lower()
    if part == "year":
        found = re.search(r"\b(19|20)\d{2}\b", low)
        return found.group(0) if found else ""
    for name in _MONTHS:
        if re.search(rf"\b{name[:3]}", low):
            return name.capitalize()
    numeric = re.search(r"\b(\d{4})-(\d{1,2})\b|\b(\d{1,2})/(\d{4})\b", low)
    if numeric:
        month = int(numeric.group(2) or numeric.group(3))
        if 1 <= month <= 12:
            return _MONTHS[month - 1].capitalize()
    return ""


# A repeated education entry's date selects, as Greenhouse's current boards
# name them: start-month--0, end-year--1. Index N is the profile's Nth row.
_EDUCATION_DATE_KEY = re.compile(r"^(start|end)-(month|year)--(\d+)$")


def education_date(profile: Profile, key: str) -> str | None:
    """The profile's answer for an education date field by its key, "" when
    the row or the date is missing, None when the key is not one."""
    found = _EDUCATION_DATE_KEY.match(key)
    if not found:
        return None
    edge, part, index = found.group(1), found.group(2), int(found.group(3))
    if index >= len(profile.education):
        return ""
    row = profile.education[index]
    return date_part(row.start if edge == "start" else row.end, part)


def profile_value(profile: Profile, fact: str) -> str:
    """The profile's answer for a fact, "" when it has none. A few facts are
    not on the profile: consent (always given), today's date, "yes" (a
    config-driven reader's over-18 check), the phone as digits."""
    if fact in _STATIC_FACTS:
        return _STATIC_FACTS[fact]
    if handler := _DERIVED_FACTS.get(fact):
        return handler(profile)
    return str(getattr(profile, fact, "") or "")


US_STATES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
    "PR": "Puerto Rico",
}


def load_profile(user_id: int) -> Profile:
    return Profile.model_validate(user_settings.profile(user_id))
