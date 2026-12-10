"""The instance time zone: validated on save, UTC by default, and carried
over from the hour an existing instance already ran on."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from api import db, time_zone
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client

_PATH = next(
    (Path(__file__).parents[1] / "alembic" / "versions").glob(
        "*_daily_ingest_hour_in_the_instance_zone.py"
    )
)


def _upgrade() -> None:
    spec = importlib.util.spec_from_file_location("instance_zone", _PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine(
        os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://")
    )
    try:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
    finally:
        engine.dispose()


def _row(key: str):
    row = db.query_one("SELECT value FROM app_config WHERE key = %s", (key,))
    return None if row is None else row["value"]


def test_a_new_instance_is_on_utc():
    assert time_zone.name() == "UTC"


def test_the_setting_takes_only_an_iana_name(client, admin_headers):
    for bad in ("Mars/Olympus_Mons", "EST-ish", "", 5):
        response = client.put(
            "/v1/admin/config/time_zone", headers=admin_headers, json={"value": bad}
        )
        assert response.status_code == 400, bad
    assert time_zone.name() == "UTC"
    response = client.put(
        "/v1/admin/config/time_zone", headers=admin_headers, json={"value": "Asia/Kolkata"}
    )
    assert response.status_code == 200, response.text
    assert time_zone.name() == "Asia/Kolkata"


def test_a_value_written_around_validation_reads_as_utc():
    db.execute("UPDATE app_config SET value = '\"Nowhere/Town\"' WHERE key = 'time_zone'")
    assert time_zone.name() == "UTC"


def test_an_existing_instance_keeps_its_hour_and_the_zone_it_meant():
    db.execute("DELETE FROM app_config WHERE key IN ('daily_ingest_hour', 'time_zone')")
    db.execute("INSERT INTO app_config (key, value) VALUES ('daily_ingest_hour_eastern', '9')")
    _upgrade()
    assert _row("daily_ingest_hour") == 9
    assert _row("time_zone") == "America/New_York"
    assert _row("daily_ingest_hour_eastern") is None


def test_an_instance_without_the_old_key_gets_the_defaults():
    db.execute("DELETE FROM app_config WHERE key IN ('daily_ingest_hour', 'time_zone')")
    _upgrade()
    assert _row("daily_ingest_hour") is None
    assert _row("time_zone") is None
