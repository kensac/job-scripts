"""Persisted settings about the instance as a whole, and their admin metadata."""

from __future__ import annotations

import zoneinfo
from typing import Annotated

from pydantic import AfterValidator

from api.config_types import ConfigKey


def _iana_zone(value: str) -> str:
    # The names the system's time zone database holds, so a value that saves
    # is one api.time_zone can load.
    if value not in zoneinfo.available_timezones():
        raise ValueError("takes an IANA time zone name, such as UTC or Europe/Berlin")
    return value


CONFIG_KEYS: dict[str, ConfigKey] = {
    # Read by api.time_zone. UTC by default: a new instance has no place yet,
    # and UTC has no daylight saving to surprise anyone.
    "time_zone": ConfigKey(
        section="Instance",
        default="UTC",
        value_type=Annotated[str, AfterValidator(_iana_zone)],
        help="The instance's time zone, as an IANA name (UTC, America/Chicago, Europe/Berlin). "
        "Boards pulled once a day are pulled at daily_ingest_hour in it; today, for an "
        "application dated automatically, a date the extension fills and a drafted answer, "
        "is today in it; and listing sites that format dates by the reader's zone are read "
        "in it.",
    ),
}
