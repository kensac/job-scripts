"""Fetch listings from the Ashby board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats import (
    ashby_text,
)
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    raise_for_board,
    url_segments,
    with_query_parameters,
)
from core.fetching.posting import JobPosting


def read_ashby(url: str, company: str) -> list[JobPosting]:
    """GET https://api.ashbyhq.com/posting-api/job-board/{board}

    One unpaged call that already carries every posting's description;
    asking for compensation too makes it the same text the resolver
    assembles. A posting the board marks unlisted is skipped.
    """
    resp = paced_get(with_query_parameters(url, includeCompensation="true"))
    raise_for_board(resp)
    out = []
    for j in resp.json().get("jobs", []):
        if not j.get("isListed", True):
            continue
        p = posting_from_listing(
            company,
            j.get("title"),
            [j.get("location"), *[s.get("location") for s in j.get("secondaryLocations") or []]],
            j.get("jobUrl"),
            iso_posted_timestamp(j.get("publishedAt")),
            raw=j,
            description=ashby_text(j) if j.get("descriptionHtml") else "",
        )
        if p:
            out.append(p)
    return out


ASHBY_API = "api.ashbyhq.com"
ASHBY_BOARD = "/posting-api/job-board/"


def ashby_board_of(url: str) -> tuple[Board, ...]:
    """The board an Ashby page, posting or embed names in its first path
    segment."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == ASHBY_API and parsed.path.startswith(ASHBY_BOARD):
        segments = url_segments(parsed.path.removeprefix(ASHBY_BOARD))
    elif host == "jobs.ashbyhq.com":
        segments = url_segments(parsed.path)
    else:
        return ()
    if not segments or segments[0] == "api":
        return ()
    return (Board(f"https://{ASHBY_API}{ASHBY_BOARD}{segments[0]}", segments[0]),)
