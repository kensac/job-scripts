"""Persisted catalog settings and their admin metadata."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, NonNegativeInt, PositiveInt

from api.config_types import ConfigKey
from core.shapes import (
    CLASSIFY_LOCATIONS_PER_CYCLE,
    EXTRACT_COMP_PER_CYCLE,
    EXTRACT_REQUIREMENTS_PER_CYCLE,
    LOCATIONS_TASK,
    ONE_PERSON_PER_CYCLE,
)

CONFIG_KEYS: dict[str, ConfigKey] = {
    # On by default: pay is read only for a posting someone will see. Off, every
    # verified-open posting in the catalog is extracted, which on one person's
    # instance is mostly postings no board shows.
    "compensation_demand_gate_enabled": ConfigKey(
        section="Catalog",
        default=True,
        value_type=bool,
        help="Extract compensation only after a posting passes an enabled personal filter, "
        "is on the board of a person without a filter, appears on a published managed "
        "board, or is personally tracked or uploaded. "
        "Existing verification and content freshness checks still apply. "
        "Already submitted batches finish normally.",
    ),
    # How stale a listing's last_seen_at may get before a pull that still
    # lists it rewrites the row only to move it. It is also how far behind its
    # source's newest row a listing may fall and still count as listed now
    # (core.catalog.LISTED_NOW). Refreshed every pull instead, the
    # timestamp alone rewrote 1.17M rows a day, 99.2% of them otherwise
    # unchanged (pg_stat_statements, 2026-10-03).
    "listings_seen_refresh_hours": ConfigKey(
        section="Catalog",
        default=24,
        value_type=PositiveInt,
        help="Hours a listed posting's last-seen time may lag before a pull rewrites the row "
        "just to update it. A posting further than this behind its board's most recently "
        "seen posting counts as no longer listed.",
    ),
    "source_title_patterns_enabled": ConfigKey(
        section="Catalog",
        default=True,
        value_type=bool,
        help="Whether source title patterns restrict which fetched postings enter the catalog. "
        "When disabled, every fetched posting is admitted while listings.kept still records "
        "whether the stored pattern matched, so the bypass remains measurable and reversible.",
    ),
    # tasks.page_text_tiering, read between steps.
    "page_text_move_enabled": ConfigKey(
        section="Catalog",
        default=True,
        value_type=bool,
        help="Move page text still stored in the database to object storage, oldest first. "
        "New fetches are written to object storage either way; switched off, a running move "
        "stops after its current step and inline text stays where it is.",
    ),
    # On by default: verification is bought only for a posting some board or
    # filter can show. Off, every eligible posting in the catalog is verified.
    "verification_reachability_gate_enabled": ConfigKey(
        section="Catalog",
        default=True,
        value_type=bool,
        help="Restrict new posting verification to jobs that can reach an entitled personal "
        "filter, the board of a person without a filter, or a published managed board after "
        "free date, location and enforced title gates. Tracked and directly imported jobs "
        "remain eligible.",
    ),
    "classify_locations_max_output_tokens": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=LOCATIONS_TASK.max_output_tokens,
        value_type=Annotated[int, Field(ge=256, le=64000)],
        help="Output-token ceiling for new location classification batches. Multi-city strings "
        "need room for every place. Incomplete answers remain rejected; existing paid batches "
        "keep their original limit. Actual spend uses tokens emitted, not this ceiling.",
    ),
    # Distinct location strings classified per hourly cycle; the default's
    # measurement is beside it in core.shapes.
    "classify_locations_per_cycle": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=CLASSIFY_LOCATIONS_PER_CYCLE,
        value_type=PositiveInt,
        help="Distinct location strings the hourly classification cycle sends to the model.",
    ),
    # Whether the hourly requirements extraction runs. Off since 2026-09-07:
    # its one consumer is the market table, and the deployed arm was measured
    # at a third of the reference's skills with seniority mostly blank. Turn
    # on from the admin config page after choosing a model worth paying for.
    "requirements_extraction_enabled": ConfigKey(
        section="Catalog",
        default=False,
        value_type=bool,
        help="Whether the hourly requirements extraction runs. Off since 2026-09-07: its one "
        "consumer is the market table and the deployed arm measured poorly; pick an arm "
        "with an experiment before turning it on.",
    ),
    # Each per-cycle size is sized for one person on one machine
    # (core.shapes.ONE_PERSON_PER_CYCLE, with its measurement); a larger
    # catalog raises the row.
    "comp_extract_per_cycle": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=EXTRACT_COMP_PER_CYCLE,
        value_type=PositiveInt,
        help="Postings the hourly compensation extraction sends to the model per cycle. "
        "The fleet budget prices a cycle at this many.",
    ),
    "requirements_extract_per_cycle": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=EXTRACT_REQUIREMENTS_PER_CYCLE,
        value_type=PositiveInt,
        help="Postings the hourly requirements extraction sends to the model per cycle, "
        "when requirements_extraction_enabled is on. The fleet budget prices a cycle at "
        "this many.",
    ),
    # Read through api.clearance_check. Off on a new instance: the check is a
    # US work-authorisation restriction, which narrows a board only for
    # someone it applies to.
    "clearance_check_enabled": ConfigKey(
        section="Catalog",
        default=False,
        value_type=bool,
        help="Apply the clearance check: hide postings that require a security clearance or "
        "citizenship, or will not sponsor a visa, from boards and lists that ask for it (a "
        "person's own setting, a board's, a public list's restricted toggle), and show the "
        "check on a posting. Verification asks it either way, in the same request as the "
        "closed check, so turning this on applies to every posting already verified, with no "
        "new model call. Boards and lists take the change in at their next refresh or run.",
    ),
    # The newest first, so a backlog cannot starve the day's postings: one
    # cycle covers the day's fresh postings and the remainder drains behind
    # it. A catalog the size of production's (3,440 postings posted within
    # three days on 2026-09-15) runs 4,000.
    "verify_new_per_cycle": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=ONE_PERSON_PER_CYCLE,
        value_type=PositiveInt,
        help="Postings without a closed or clearance verdict that the hourly verification "
        "sends to the model per cycle, newest first.",
    ),
    "reverify_days": ConfigKey(
        section="Catalog",
        default=7,
        value_type=PositiveInt,
        help="Days a posting on someone's board keeps its closed verdict before the hourly "
        "re-verification fetches the page and asks again.",
    ),
    # An emergency brake, not a size: the re-check population is whatever
    # went stale, and the shadow report compares that whole population and
    # shows this cap beside it.
    "reverify_per_cycle": ConfigKey(
        section="Catalog",
        tier="advanced",
        default=0,
        value_type=NonNegativeInt,
        help="Most postings one re-verification cycle re-checks. 0 means no limit.",
    ),
}
