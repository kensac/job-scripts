"""Search presets: a starting point a person picks for their search.

A preset is a filter prompt with the screens written for it and what For you
ranks. Applying one (api.routers.filtering.search_presets) writes ordinary
settings the person then owns and edits: a filter holding the prompt, and
their `for_you_scope`. Nothing reads which preset was picked to decide
anything; it is kept only as the person's answer.

A screen is keyed by the exact hash of the prompt it was written for
(core.screening, core.pay_screen), so a filter holding a preset's prompt
unedited is screened, and an edit drops its screens, as it does for any
filter. Each prompt states every rule its screens apply, so a screen skips
only postings the prompt rejects. Measured 2026-12-05 on each prompt
(claude-haiku-5-5, 2,000 verified-open postings, seed presets-2026-12-05,
tools.evaluation.run_experiment --preset): software, data and ML keeps 116,
and its title and pay screens skip 861 postings, none of them a keep; any
field keeps 876, and its title screen skips 489, 6 of them keeps: three
Lockheed "Sr - E3" or "Staff - E4" titles the model read as level
numbered, a "Senior EPM Analyst", a "Lead ... Project Manager" and a
pharmacy technician supervisor, all senior or listed-occupation titles the
search profile leaves out. The software prompt first kept 289,
some 110 of them sales, finance, project-management and non-software
engineering roles: it listed only what to reject, and "When uncertain,
KEEP" kept the rest. It now rejects any other kind of work and
people-management roles.

**A preset is never edited in place.** Every adopter's filter holds the
prompt as it was, and its screens are found by that prompt's hash, so an
edit would drop the screens of everyone who adopted it. A different prompt
is a new preset. `tests/test_search_presets.py` pins each prompt's hash.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.filters import compute_filter_hash
from core.pay_screen import PayRecipe
from core.screening import Recipe
from core.tech_scope import SOFTWARE_DATA_ML, ForYouScope

PresetKey = Literal["software_data_ml", "any_field"]


@dataclass(frozen=True)
class SearchPreset:
    key: PresetKey
    name: str
    description: str
    filter_name: str
    prompt: str
    title_screen: Recipe | None
    pay_screen: PayRecipe | None
    for_you_scope: ForYouScope | None
    on_ambiguous: str = "keep"

    @property
    def prompt_hash(self) -> str:
        return compute_filter_hash(self.prompt, self.on_ambiguous)


_LEVELS = (
    "- An internship, co-op or apprenticeship.\n"
    "- A title that names a senior, staff, principal or lead level, unless it also names an "
    "entry, junior, new-grad or mid level, or a level number (I, II, III). Staff "
    "Accountant, Staff Nurse and Member of Technical Staff name a role, not a level.\n"
)
_OCCUPATIONS = (
    "- Clinical care (nursing, pharmacy, therapy, phlebotomy, dental hygiene, radiologic "
    "technology), "
    "retail and store work, customer service representatives, driving and delivery, and "
    "hospitality and cleaning work.\n"
)

SOFTWARE_DATA_ML_PRESET = SearchPreset(
    key="software_data_ml",
    name="Software, data and ML",
    description=(
        "Entry to mid-level software engineering, data and machine learning roles. Leaves out "
        "other kinds of work, people-management, internships, senior-only roles, hourly, "
        "field and operations roles, and postings "
        "whose stated base pay tops out under $150,000 a year. For you ranks software, data "
        "and ML postings."
    ),
    filter_name="Software, data and ML",
    prompt=(
        "Candidate: early in their career, looking for software engineering, data and machine "
        "learning roles: backend, frontend, full-stack, mobile, infrastructure, platform, "
        "cloud, DevOps and SRE, security engineering, data engineering, data science and "
        "analytics, and ML or AI engineering.\n"
        "\n"
        "KEEP (do not filter):\n"
        "- Software, data and ML roles at entry, junior, new-grad or mid level, at any kind "
        "of employer.\n"
        "- A title that names an entry, junior or mid level beside a senior one, and "
        '"Member of Technical Staff".\n'
        "- A posting that states no pay.\n"
        "\n"
        "FILTER OUT if ANY of these apply (each is sufficient on its own):\n"
        "- The role is not hands-on software, data or ML work: sales, account management, "
        "marketing, finance, accounting, audit, compliance, legal, HR, recruiting, consulting, "
        "project, program or product management, operations, supply chain and planning, "
        "design, and mechanical, electrical, civil, hardware or other non-software "
        "engineering are all filtered, whatever the employer.\n"
        "- A people-management role: manager, director, head of, vice president.\n"
        + _LEVELS
        + "- An hourly, part-time, per-diem, seasonal or temporary role, or a technician, "
        "field service, operator or operations support role, unless the title also names "
        "software, data or ML work.\n"
        + _OCCUPATIONS
        + "- The posting states base pay whose top is under $150,000 a year (hourly rates "
        "annualized at 2,080 hours).\n"
        "\n"
        "When uncertain, KEEP."
    ),
    title_screen="levels_roles_occupations_v1",
    pay_screen="stated_base_under_150k_v1",
    for_you_scope=SOFTWARE_DATA_ML,
)

ANY_FIELD_PRESET = SearchPreset(
    key="any_field",
    name="Any field",
    description=(
        "Entry to mid-level professional roles in any field. Leaves out internships, "
        "senior-only roles, and clinical care, retail, customer service, driving and "
        "hospitality work. Sets no pay bar, and leaves what For you ranks as it is."
    ),
    filter_name="Any field",
    prompt=(
        "Candidate: early in their career, open to professional roles in any field.\n"
        "\n"
        "KEEP (do not filter):\n"
        "- Entry, junior, new-grad and mid-level roles in any professional field: "
        "engineering, technology, data, science and research, finance and accounting, "
        "consulting, operations, product, design, marketing, sales, policy and the like.\n"
        "- A title that names an entry, junior or mid level beside a senior one.\n"
        "\n"
        "FILTER OUT if ANY of these apply (each is sufficient on its own):\n"
        + _LEVELS
        + _OCCUPATIONS
        + "\n"
        "When uncertain, KEEP."
    ),
    title_screen="levels_occupations_v1",
    pay_screen=None,
    for_you_scope=None,
)

PRESETS: dict[str, SearchPreset] = {p.key: p for p in (SOFTWARE_DATA_ML_PRESET, ANY_FIELD_PRESET)}

# Each preset's screens, by the hash of its prompt; api.prompt_screens lays the
# instance's own title_screens and pay_screens over them.
TITLE_SCREENS: dict[str, Recipe] = {
    p.prompt_hash: p.title_screen for p in PRESETS.values() if p.title_screen
}
PAY_SCREENS: dict[str, PayRecipe] = {
    p.prompt_hash: p.pay_screen for p in PRESETS.values() if p.pay_screen
}
