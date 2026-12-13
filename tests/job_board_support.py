"""Catalog rows for tests of the person's board (/v1/user/jobs) and its cuts.

Board tests usually need a posting in a subscribed source whose closed check
passed; subscribe with tests.factories.users.subscribe.
"""

from __future__ import annotations

from api import db
from core.verdicts.ledger import add_ai_result
from tests.factories.jobs import upload

# Searches whose text must match literally: (search, a title that contains it,
# a decoy title the search would match if `%`, `_` or the backslash kept their
# LIKE meanings).
LIKE_LITERALS = [
    ("100%", "Pay 100% remote", "Pay 1000 remote"),
    ("c_level", "c_level advisor", "cxlevel advisor"),
    ("a\\b", "a\\b tester", "ab tester"),
]


def insert_job(
    source: str,
    url: str,
    active: bool = True,
    uploaded_by=None,
    locations=None,
    terms=None,
    date_posted=None,
    company: str = "Acme",
    title: str = "Engineer",
) -> int:
    """Insert one posting with the listing fields board filters read
    (locations, terms, date_posted). Unlike tests.factories.jobs.make_job, a
    url already in the catalog is an error rather than an update."""
    row = db.query_one(
        """
        INSERT INTO jobs (url, raw_url, company, title, locations, terms, source, active,
                          available, date_posted)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            url,
            url,
            company,
            title,
            locations or [],
            terms or [],
            source,
            active,
            active,  # stored availability, as a source listing it leaves it
            date_posted,
        ),
    )
    if uploaded_by is not None:
        upload(row["id"], uploaded_by)
    return row["id"]


def pass_closed_check(url: str) -> None:
    """Record that the posting is still open, which the board requires."""
    add_ai_result(url, "passed", check_type="closed")


def board_job_ids(payload: dict) -> set:
    """The job ids on one page of a /v1/user/jobs response."""
    return {r["job_id"] for r in payload["rows"]}
