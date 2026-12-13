"""A listing source, and how often it is pulled."""

from __future__ import annotations

from api import db
from tests.config_support import write_config
from tests.factories.names import unique


def make_source(name: str | None = None, *, active: bool = True) -> str:
    """A source with a listings url under .test; returns its name."""
    name = name or unique("source-")
    db.execute(
        "INSERT INTO sources (name, listings_url, active) VALUES (%s, %s, %s) "
        "ON CONFLICT (name) DO UPDATE SET active = EXCLUDED.active",
        (name, f"https://{name}.test/jobs.json", active),
    )
    return name


def pull_every(name: str, hours: int) -> None:
    """Pull source `name` every `hours` hours: its computed interval and its
    cap both (api.sources.cadence), with the ceiling raised to a week so the
    interval is exactly `hours`."""
    write_config("ingest_ceiling_hours", 168)
    db.execute(
        "UPDATE sources SET pull_interval_hours = %s, pull_cap_hours = %s WHERE name = %s",
        (hours, hours, name),
    )
