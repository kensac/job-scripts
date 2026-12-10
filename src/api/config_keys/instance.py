"""Persisted settings about the instance as a whole, and their admin metadata."""

from __future__ import annotations

import zoneinfo
from typing import Annotated

from pydantic import AfterValidator, PositiveInt

from api.config_types import ConfigKey, by_key


def _iana_zone(value: str) -> str:
    # The names the system's time zone database holds, so a value that saves
    # is one api.time_zone can load.
    if value not in zoneinfo.available_timezones():
        raise ValueError("takes an IANA time zone name, such as UTC or Europe/Berlin")
    return value


# Read by api.time_zone. UTC by default: a new instance has no place yet,
# and UTC has no daylight saving to surprise anyone.
TIME_ZONE = ConfigKey[str](
    key="time_zone",
    label="Time zone",
    tier="basic",
    section="Instance",
    default="UTC",
    value_type=Annotated[str, AfterValidator(_iana_zone)],
    help="The instance's time zone, as an IANA name (UTC, America/Chicago, Europe/Berlin). "
    "Boards pulled once a day are pulled at daily_ingest_hour in it; today, for an "
    "application dated automatically, a date the extension fills and a drafted answer, "
    "is today in it; and listing sites that format dates by the reader's zone are read "
    "in it.",
)

# Read by api.health.releases. Off by default: the instance contacts
# nothing it was not configured to, and this check reaches GitHub.
UPDATE_CHECK = ConfigKey[bool](
    key="update_check",
    label="Check for new releases",
    tier="basic",
    section="Instance",
    default=False,
    value_type=bool,
    help="Ask GitHub a few times a day which release of Job Scripts is newest, and open "
    "a release_available alert for administrators while this instance runs an older "
    "one. The request names no person and no instance, but GitHub sees the address it "
    "comes from. A build of main has no release to compare and is never flagged.",
)

# Read by tasks.payload_collection, which says how a run decides. A dry
# run by default: a new instance has nothing to collect, and an
# administrator turns deletion on after reading what a dry run reports.
PAYLOAD_COLLECTION_MODE = ConfigKey[str](
    key="payload_collection_mode",
    label="Payload collection",
    group="Payload collection",
    section="Instance",
    default="dry_run",
    value_type=str,
    choices=("off", "dry_run", "collect"),
    help="Payload objects no row references (replaced listing values, uploads whose "
    "write lost a race, request bundles superseded by newer ones) are found once a day. "
    "dry_run reports what would be deleted and writes nothing; collect marks them and "
    "deletes them on a later run; off skips the run. Referenced objects and uploaded "
    "resume files are never touched.",
)

# An object written this recently is never marked, however unreferenced:
# a writer uploads before its row exists. Seven days is longer than any
# task has run (ingest_source's longest in the 30 days to 2026-12-09 was
# 4.2 hours) and than a provider batch's 24-hour completion window.
PAYLOAD_COLLECTION_GRACE_DAYS = ConfigKey[int](
    key="payload_collection_grace_days",
    label="Keep unreferenced payloads for",
    group="Payload collection",
    section="Instance",
    default=7,
    value_type=PositiveInt,
    unit="days",
    help="An unreferenced payload object is marked only once it was last written at "
    "least this long ago.",
)

# How long a mark stands before a run may delete its object. It bounds
# the one case the claims cannot see: a writer that read a reference, or
# uploaded, before the mark existed and commits after the sweep looks.
# A day is one run of the daily schedule and several times the longest
# task (4.2 hours, ingest_source, 30 days to 2026-12-09).
PAYLOAD_COLLECTION_SETTLE_HOURS = ConfigKey[int](
    key="payload_collection_settle_hours",
    label="Wait before deleting a marked payload",
    group="Payload collection",
    section="Instance",
    default=24,
    value_type=PositiveInt,
    unit="hours",
    help="A marked object is deleted by the first run at least this long after it was "
    "marked, if nothing references it by then. Longer than any task runs.",
)

# Read by core.payloads.objects (COMPRESSING, which repeats this default
# because core cannot import the registry) on every payload upload, and
# by tasks.payload_compression. Off by default because a process from
# before compressed objects existed refuses one as corrupt: turn it on
# once every host runs a release that reads them.
PAYLOAD_COMPRESSION_MODE = ConfigKey[str](
    key="payload_compression_mode",
    label="Payload compression",
    group="Payload storage",
    section="Instance",
    default="off",
    value_type=str,
    choices=("off", "write", "migrate"),
    help="How payload objects are stored. off writes new objects as plain JSON; write "
    "stores new objects compressed (zstd), a fifth to a third of their size; migrate "
    "does that and also rewrites the objects already stored as plain JSON, a bounded "
    "run each cycle until none is left. Every object is read either way, and turning "
    "this back to off changes no object already written. Every host must run a "
    "release that reads compressed objects before this leaves off.",
)

CONFIG_KEYS = by_key(
    TIME_ZONE,
    UPDATE_CHECK,
    PAYLOAD_COLLECTION_MODE,
    PAYLOAD_COLLECTION_GRACE_DAYS,
    PAYLOAD_COLLECTION_SETTLE_HOURS,
    PAYLOAD_COMPRESSION_MODE,
)
