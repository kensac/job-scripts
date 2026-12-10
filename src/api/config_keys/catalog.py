"""Persisted catalog settings and their admin metadata."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, NonNegativeInt, PositiveInt

from api.config_types import ConfigKey, by_key
from core.shapes import (
    CLASSIFY_LOCATIONS_PER_CYCLE,
    EXTRACT_COMP_PER_CYCLE,
    EXTRACT_REQUIREMENTS_PER_CYCLE,
    LOCATIONS_TASK,
    ONE_PERSON_PER_CYCLE,
)

# On by default: pay is read only for a posting someone will see. Off, every
# verified-open posting in the catalog is extracted, which on one person's
# instance is mostly postings no board shows.
COMPENSATION_DEMAND_GATE_ENABLED = ConfigKey[bool](
    key="compensation_demand_gate_enabled",
    label="Extract pay only on demand",
    group="Extraction",
    section="Catalog",
    default=True,
    value_type=bool,
    help="Extract compensation only after a posting passes an enabled personal filter, "
    "is on the board of a person without a filter, appears on a published managed "
    "board, or is personally tracked or uploaded. "
    "Existing verification and content freshness checks still apply. "
    "Already submitted batches finish normally.",
)

# How stale a listing's last_seen_at may get before a pull that still
# lists it rewrites the row only to move it. It is also how far behind its
# source's newest row a listing may fall and still count as listed now
# (core.catalog.LISTED_NOW). Refreshed every pull instead, the
# timestamp alone rewrote 1.17M rows a day, 99.2% of them otherwise
# unchanged (pg_stat_statements, 2026-10-03).
LISTINGS_SEEN_REFRESH_HOURS = ConfigKey[int](
    key="listings_seen_refresh_hours",
    label="Last-seen refresh interval",
    group="Ingest",
    unit="hours",
    section="Catalog",
    default=24,
    value_type=PositiveInt,
    help="Hours a listed posting's last-seen time may lag before a pull rewrites the row "
    "just to update it. A posting further than this behind its board's most recently "
    "seen posting counts as no longer listed.",
)

SOURCE_TITLE_PATTERNS_ENABLED = ConfigKey[bool](
    key="source_title_patterns_enabled",
    label="Source title patterns",
    group="Ingest",
    section="Catalog",
    default=True,
    value_type=bool,
    help="Whether source title patterns restrict which fetched postings enter the catalog. "
    "When disabled, every fetched posting is admitted while listings.kept still records "
    "whether the stored pattern matched, so the bypass remains measurable and reversible.",
)

# On by default: verification is bought only for a posting some board or
# filter can show. Off, every eligible posting in the catalog is verified.
VERIFICATION_REACHABILITY_GATE_ENABLED = ConfigKey[bool](
    key="verification_reachability_gate_enabled",
    label="Verify only reachable postings",
    group="Verification",
    section="Catalog",
    default=True,
    value_type=bool,
    help="Restrict new posting verification to jobs that can reach an entitled personal "
    "filter, the board of a person without a filter, or a published managed board after "
    "free date, location and enforced title gates. Tracked and directly imported jobs "
    "remain eligible.",
)

CLASSIFY_LOCATIONS_MAX_OUTPUT_TOKENS = ConfigKey[int](
    key="classify_locations_max_output_tokens",
    label="Location classification output ceiling",
    group="Extraction",
    unit="tokens",
    section="Catalog",
    default=LOCATIONS_TASK.max_output_tokens,
    value_type=Annotated[int, Field(ge=256, le=64000)],
    help="Output-token ceiling for new location classification batches. Multi-city strings "
    "need room for every place. Incomplete answers remain rejected; existing paid batches "
    "keep their original limit. Actual spend uses tokens emitted, not this ceiling.",
)

# Distinct location strings classified per hourly cycle; the default's
# measurement is beside it in core.shapes.
CLASSIFY_LOCATIONS_PER_CYCLE = ConfigKey[int](
    key="classify_locations_per_cycle",
    label="Locations classified per cycle",
    group="Extraction",
    section="Catalog",
    default=CLASSIFY_LOCATIONS_PER_CYCLE,
    value_type=PositiveInt,
    help="Distinct location strings the hourly classification cycle sends to the model.",
)

# Whether the hourly requirements extraction runs. Off since 2026-09-07:
# its one consumer is the market table, and the deployed arm was measured
# at a third of the reference's skills with seniority mostly blank. Turn
# on from the admin config page after choosing a model worth paying for.
REQUIREMENTS_EXTRACTION_ENABLED = ConfigKey[bool](
    key="requirements_extraction_enabled",
    label="Requirements extraction",
    group="Extraction",
    section="Catalog",
    default=False,
    value_type=bool,
    help="Whether the hourly requirements extraction runs. Off since 2026-09-07: its one "
    "consumer is the market table and the deployed arm measured poorly; pick an arm "
    "with an experiment before turning it on.",
)

# Each per-cycle size is sized for one person on one machine
# (core.shapes.ONE_PERSON_PER_CYCLE, with its measurement); a larger
# catalog raises the row.
COMP_EXTRACT_PER_CYCLE = ConfigKey[int](
    key="comp_extract_per_cycle",
    label="Pay extractions per cycle",
    group="Extraction",
    section="Catalog",
    default=EXTRACT_COMP_PER_CYCLE,
    value_type=PositiveInt,
    help="Postings the hourly compensation extraction sends to the model per cycle. "
    "The fleet budget prices a cycle at this many.",
)

REQUIREMENTS_EXTRACT_PER_CYCLE = ConfigKey[int](
    key="requirements_extract_per_cycle",
    label="Requirements extractions per cycle",
    group="Extraction",
    section="Catalog",
    default=EXTRACT_REQUIREMENTS_PER_CYCLE,
    value_type=PositiveInt,
    help="Postings the hourly requirements extraction sends to the model per cycle, "
    "when requirements_extraction_enabled is on. The fleet budget prices a cycle at "
    "this many.",
)

# Read through api.clearance_check. Off on a new instance: the check is a
# US work-authorisation restriction, which narrows a board only for
# someone it applies to.
CLEARANCE_CHECK_ENABLED = ConfigKey[bool](
    key="clearance_check_enabled",
    label="Clearance check",
    tier="basic",
    group="Verification",
    section="Catalog",
    default=False,
    value_type=bool,
    help="Apply the clearance check: hide postings that require a security clearance or "
    "citizenship, or will not sponsor a visa, from boards and lists that ask for it (a "
    "person's own setting, a board's, a public list's restricted toggle), and show the "
    "check on a posting. Verification asks it either way, in the same request as the "
    "closed check, so turning this on applies to every posting already verified, with no "
    "new model call. Boards and lists take the change in at their next refresh or run.",
)

# The newest first, so a backlog cannot starve the day's postings: one
# cycle covers the day's fresh postings and the remainder drains behind
# it. A catalog the size of production's (3,440 postings posted within
# three days on 2026-09-15) runs 4,000.
VERIFY_NEW_PER_CYCLE = ConfigKey[int](
    key="verify_new_per_cycle",
    label="New postings verified per cycle",
    group="Verification",
    section="Catalog",
    default=ONE_PERSON_PER_CYCLE,
    value_type=PositiveInt,
    help="Postings without a closed or clearance verdict that the hourly verification "
    "sends to the model per cycle, newest first.",
)

REVERIFY_DAYS = ConfigKey[int](
    key="reverify_days",
    label="Re-verify open postings after",
    group="Verification",
    unit="days",
    section="Catalog",
    default=7,
    value_type=PositiveInt,
    help="Days a posting on someone's board keeps its closed verdict before the hourly "
    "re-verification fetches the page and asks again.",
)

# An emergency brake, not a size: the re-check population is whatever
# went stale, and the shadow report compares that whole population and
# shows this cap beside it.
REVERIFY_PER_CYCLE = ConfigKey[int](
    key="reverify_per_cycle",
    label="Postings re-verified per cycle",
    group="Verification",
    section="Catalog",
    default=0,
    value_type=NonNegativeInt,
    help="Most postings one re-verification cycle re-checks. 0 means no limit.",
)

CONFIG_KEYS = by_key(
    COMPENSATION_DEMAND_GATE_ENABLED,
    LISTINGS_SEEN_REFRESH_HOURS,
    SOURCE_TITLE_PATTERNS_ENABLED,
    VERIFICATION_REACHABILITY_GATE_ENABLED,
    CLASSIFY_LOCATIONS_MAX_OUTPUT_TOKENS,
    CLASSIFY_LOCATIONS_PER_CYCLE,
    REQUIREMENTS_EXTRACTION_ENABLED,
    COMP_EXTRACT_PER_CYCLE,
    REQUIREMENTS_EXTRACT_PER_CYCLE,
    CLEARANCE_CHECK_ENABLED,
    VERIFY_NEW_PER_CYCLE,
    REVERIFY_DAYS,
    REVERIFY_PER_CYCLE,
)
