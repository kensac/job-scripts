"""5fcf76aa70b5 rejects every page fetch of a Google careers posting, at any
spelling and by any reader but a board's record, and every static fetch of a
posting page on eightfold.ai, which d4aacf84d28d's narrower patterns left."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from api import db

_PATH = next((Path(__file__).parents[1] / "alembic" / "versions").glob("5fcf76aa70b5_*.py"))

GOOGLE = "https://www.google.com/about/careers/applications/jobs/results/115425717126079174"


def _upgrade() -> None:
    spec = importlib.util.spec_from_file_location("reject_site_pages", _PATH)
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


def _fetch(url: str, method: str, status: str = "passed") -> int:
    row = db.query_one(
        "INSERT INTO page_fetches (url, status, method, content) VALUES (%s, %s, %s, %s) "
        "RETURNING id",
        (url, status, method, "page" if status == "passed" else None),
    )
    assert row is not None
    return row["id"]


def test_rejects_the_site_pages_the_first_cleanup_missed():
    site = {
        _fetch(GOOGLE, "scraped"),
        _fetch(GOOGLE, "verification"),
        _fetch(f"{GOOGLE}-software-engineering-intern", "unknown"),
        _fetch("https://careers.google.com/jobs/results/115425717126079174-x/", "static"),
        _fetch("https://elcompanies.eightfold.ai/careers/job/private?pid=1168275524185", "static"),
        _fetch("https://aexp.eightfold.ai/careers/job/29705941?hl=en&domain=aexp.com", "static"),
    }
    kept = {
        _fetch(GOOGLE, "ats text"),
        _fetch(GOOGLE, "listing text"),
        _fetch(GOOGLE, "fetch returned nothing", status="failed"),
        # A browser read of an Eightfold posting is often the posting.
        _fetch("https://starbucks.eightfold.ai/careers/job/481078166376", "scraped"),
        _fetch("https://www.google.com/about/careers/applications/", "static"),
    }
    already = _fetch("https://acme.eightfold.ai/careers/job/1", "static")
    db.execute("INSERT INTO page_text_rejections (fetch_id) VALUES (%s)", (already,))

    _upgrade()

    rejected = {r["fetch_id"] for r in db.query("SELECT fetch_id FROM page_text_rejections")}
    assert rejected == site | {already}
    assert not rejected & kept
