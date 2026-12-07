"""Listing fetchers: one per board format, chosen by the listings URL.

A source is a URL, so the format is read off the URL rather than stored beside
it. The applicant-tracking systems publish their boards on hosts of their own,
and the GitHub aggregators publish a markdown table or a JSON file. Every
fetcher returns the same JobPosting, so ingest, the catalog and the checks
never learn which board a posting came from.

A company board lists every opening, most of them senior. Ingest normally
applies the source's title_pattern before anything downstream sees the
postings, because verify_new checks every active posting with cached text
regardless of who subscribed: SpaceX listed 2,309 openings on 2026-09-04, of
which 68 read as entry level, and without the pattern the other 2,241 would
each cost a closed and a clearance check. The persisted fleet switch can bypass
admission without deleting the pattern or its match evidence.
"""

from __future__ import annotations

import logging

import requests

from core.fetching.boards.apple import _APPLE_PAGE
from core.fetching.boards.common import (
    BOARD_NOT_FOUND,
    BoardNotFound,
    PartialPull,
    _session,
    _stdlib_session,
    is_board_not_found,
)
from core.fetching.boards.common import posting_from_listing as _posting
from core.fetching.boards.dates import posted_ts
from core.fetching.boards.formats import FORMATS, BoardFormat, format_for_url
from core.fetching.boards.markdown import parse_markdown
from core.fetching.boards.workday import _WORKDAY_PAGE, _WORKDAY_WINDOW, _workday_locations
from core.fetching.listings import fetch_job_postings
from core.fetching.posting import JobPosting

__all__ = [
    "AUTHORITATIVE",
    "BOARD_NOT_FOUND",
    "NEEDS_COMPANY",
    "TEXT_NEEDS_BROWSER",
    "_APPLE_PAGE",
    "_WORKDAY_PAGE",
    "_WORKDAY_WINDOW",
    "BoardFormat",
    "BoardNotFound",
    "PartialPull",
    "_posting",
    "_session",
    "_stdlib_session",
    "_workday_locations",
    "fetch_listings",
    "format_for_url",
    "is_board_not_found",
    "kind",
    "parse_markdown",
    "posted_ts",
    "requests",
]

logger = logging.getLogger(__name__)


# Keep the established public sets derived from the format catalog.
NEEDS_COMPANY = frozenset(
    board_format.name for board_format in FORMATS if board_format.needs_company
)
AUTHORITATIVE = frozenset(
    board_format.name for board_format in FORMATS if board_format.authoritative
)
TEXT_NEEDS_BROWSER = frozenset(
    board_format.name for board_format in FORMATS if board_format.text_needs_browser
)


def kind(url: str) -> str:
    """The listing format selected by a source URL."""
    return format_for_url(url).name


def fetch_listings(
    url: str, company: str | None = None, *, time_zone: str = "UTC"
) -> list[JobPosting]:
    """Every posting a source's listings URL lists, read by its format's
    reader. Raises `PartialPull` when the reader could not prove it saw
    every posting, and `BoardNotFound` when the platform says the board does
    not exist. `time_zone` is the instance's, for the fallback readers
    of sites that format dates in the reader's zone."""
    board_format = format_for_url(url)
    if board_format.reader is None:
        return fetch_job_postings(url, time_zone)
    company = (company or "").strip()
    # The source's company is the only company these rows get. Fetched without
    # one, every posting is stored nameless and the pull reads as a success:
    # 884 Lever and Ashby sources inserted without one on 2026-09-12 left
    # 71,070 nameless jobs by 2026-11-01. Failing the pull puts the source on
    # the failure path, which ends on the sources_switched_off warning.
    if board_format.needs_company and not company:
        raise ValueError(f"a {board_format.name} board names no company; set the source's company")
    postings = board_format.reader(url, company)
    # Debug: the pull's own summary (tasks.ingest) and its task progress carry
    # the count.
    logger.debug(f"Fetched {len(postings)} postings from {url}")
    return postings
