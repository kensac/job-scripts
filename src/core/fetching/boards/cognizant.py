"""Fetch listings from Cognizant's careers feed."""

from __future__ import annotations

import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from core.fetching.boards.common import (
    PartialPull,
    iter_board_xml,
    location_label,
    paced_get,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

COGNIZANT_HOST = "careers.cognizant.com"
# The feed under any of the site's editions (global-en, us-en, india-en,
# apj-ph, ...). Every edition's feed held the same 1,840 postings on
# 2026-12-13, each linking them under its own edition.
COGNIZANT_FEED = re.compile(r"/(?P<edition>[a-z]+-[a-z]+)/jobs/xml/?")

# The fields a feed row carries beside its text, kept as its raw record.
_COGNIZANT_FIELDS = (
    "requisitionid",
    "date",
    "lastactivitydate",
    "city",
    "state",
    "country",
    "jobtype",
    "category",
    "remotetype",
)


def read_cognizant(url: str, company: str) -> list[JobPosting]:
    """GET https://careers.cognizant.com/{edition}/jobs/xml/, then
    GET https://careers.cognizant.com/{edition}/jobs/

    The feed is one Indeed-style XML document (`<source>` of `<job>`) of
    every open posting with its date, primary place and description: 1,840
    on 2026-12-13, about 10 MB, so it is read a row at a time. It states no
    count; the site's list page states one on its results grid
    (`data-results`), and a pull holding fewer distinct postings than that
    is partial. They agreed, 1,840 each, on all eight editions, and a walk
    of all 184 list pages found nothing the feed lacked (2026-12-13).

    The feed's description is not the whole posting: the page adds the
    "Additional employment information" section (pay note, sponsorship,
    accommodation), so no text is stored from the feed and the posting page,
    server rendered, is read by the static tier.
    """
    edition = COGNIZANT_FEED.fullmatch(urlparse(url).path)
    if edition is None:
        raise ValueError(f"not a Cognizant feed URL: {url}")
    resp = paced_get(url, headers={"Accept": "text/xml"})
    resp.raise_for_status()
    seen: dict[str, JobPosting] = {}
    for job in iter_board_xml(resp.content, "source", "job"):
        raw = {field: job.findtext(field) or "" for field in _COGNIZANT_FIELDS}
        posting = posting_from_listing(
            company,
            job.findtext("title"),
            [
                location_label(
                    {"city": raw["city"], "region": raw["state"], "country": raw["country"]}
                )
            ],
            job.findtext("url"),
            int(parsedate_to_datetime(raw["date"]).timestamp()) if raw["date"] else 0,
            raw=raw,
        )
        if posting and posting.url not in seen:
            seen[posting.url] = posting
    postings = list(seen.values())
    if len(postings) < _cognizant_stated(edition["edition"]):
        raise PartialPull(postings)
    return postings


def _cognizant_stated(edition: str) -> int:
    """The count the site's list page states for every open posting."""
    resp = paced_get(f"https://{COGNIZANT_HOST}/{edition}/jobs/", headers={"Accept": "text/html"})
    resp.raise_for_status()
    grid = BeautifulSoup(resp.text, "html.parser").select_one(
        "#js-job-search-results[data-results]"
    )
    # Without the count the pull cannot be proved whole, and a page that
    # lost its grid is not a board with no postings.
    if grid is None:
        raise ValueError(f"{COGNIZANT_HOST}/{edition}/jobs/ states no count")
    return int(str(grid["data-results"]))
