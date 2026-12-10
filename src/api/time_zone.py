"""The instance's time zone (the `time_zone` setting), for anything that
means a wall-clock hour or a calendar day rather than an instant.

Instants are stored and compared in UTC everywhere; this is only for the
places a person's day is the unit: the hour daily boards are pulled, the
date an application is filled in with, the zone a listing site formats its
dates in. The container's own TZ is never read, so two hosts set
differently still agree.
"""

from __future__ import annotations

import datetime
import logging
import zoneinfo

from api.config import legacy_get_config

logger = logging.getLogger(__name__)


def name() -> str:
    """The IANA name of the instance's zone. The setting is validated on
    save; a value written around that falls back to UTC, loudly."""
    value = legacy_get_config("time_zone")
    try:
        zoneinfo.ZoneInfo(value)
    except TypeError, ValueError, zoneinfo.ZoneInfoNotFoundError:
        logger.error("time_zone %r is not a time zone; using UTC", value)
        return "UTC"
    return value


def zone() -> zoneinfo.ZoneInfo:
    return zoneinfo.ZoneInfo(name())


def today() -> datetime.date:
    """Today's date in the instance's zone."""
    return datetime.datetime.now(zone()).date()
