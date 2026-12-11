"""One board's listings and an ingest that stores them, for tests of the
`listings` table and of where its text and raw records are held."""

from __future__ import annotations

import asyncio
import hashlib

from api import db
from api.ai import verdicts
from core.fetching.boards import formats
from core.fetching.posting import JobPosting
from tasks import ingest
from tests.factories.tasks import make_task

TODAY = 2_000_000_000


def posting(title: str, url: str) -> JobPosting:
    return JobPosting(
        company="Acme",
        locations=["Austin, TX"],
        title=title,
        url=url,
        terms=[],
        active=True,
        date_posted=TODAY,
        raw_url="",
    )


LISTED = [
    posting("Software Engineer, New Grad", "https://boards.greenhouse.io/acme/jobs/1"),
    posting("Software Engineer", "https://boards.greenhouse.io/acme/jobs/2"),
    posting("Senior Software Engineer", "https://boards.greenhouse.io/acme/jobs/3"),
    posting("Quantitative Researcher", "https://boards.greenhouse.io/acme/jobs/4"),
]

# Digests do not compress, so these are stored out of line in TOAST: the case
# where rewriting an unchanged value costs the most.
LONG_TEXT = "".join(hashlib.sha256(b"text%d" % i).hexdigest() for i in range(150))
LONG_RAW = {"id": 7, "metadata": [hashlib.sha256(b"raw%d" % i).hexdigest() for i in range(150)]}


def ingest_listed(monkeypatch, listed):
    """Run the ingest handler for source 'acme' with the board returning
    `listed` and no posting page fetched."""

    async def no_fetch(*a, **kw):
        return None, None

    monkeypatch.setattr(formats, "fetch_listings", lambda url, company=None, **_: listed)
    monkeypatch.setattr(verdicts, "refresh_content", no_fetch)
    task_id = make_task("ingest_source", {"source": "acme"}, status="running")
    asyncio.run(ingest.handle_ingest_source(task_id, {"source": "acme"}))


def row_versions() -> dict[str, tuple[str, str]]:
    """Each row's physical version. A new xmin means the row was rewritten,
    whatever the values in it say."""
    return {
        r["url"]: (r["xmin"], r["ctid"])
        for r in db.query("SELECT url, xmin::text AS xmin, ctid::text AS ctid FROM listings")
    }
