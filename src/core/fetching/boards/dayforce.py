"""Fetch listings from the Dayforce board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    PartialPull,
    iso_posted_timestamp,
    paced_get,
    paced_post,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

DAYFORCE_HOST = "jobs.dayforcehcm.com"
# A culture code as Dayforce spells it in a path: en-US, fr-CA, zh-Hans.
_DAYFORCE_CULTURE = re.compile(r"[a-z]{2}(?:-[A-Za-z0-9]{2,4})?")
# The listings URL is the careers site's search page:
# /{culture}/{client namespace}/{career site code}.
DAYFORCE_BOARD = re.compile(r"/([a-z]{2}(?:-[A-Za-z0-9]{2,4})?)/([^/]+)/([^/]+)/?")
# The culture a board is read in when its URL names none. The older
# CandidatePortal links redirect to the site without one, which serves en-US.
_DAYFORCE_DEFAULT_CULTURE = "en-US"
# Paths under the host that are the site's own, not a client namespace.
_DAYFORCE_NOT_CLIENTS = frozenset({"api", "_next"})
# The most postings the search reaches: Parking Management's board stated
# 500, its page at 500 was empty, and a search for "Manager" alone stated
# 500 while "Valet" stated 457 and "Shuttle" 393 (2026-11-28). A stated
# count at the window is the window, not the board.
_DAYFORCE_WINDOW = 500


def dayforce_board_of(url: str) -> tuple[Board, ...]:
    """The board a page on jobs.dayforcehcm.com belongs to. The older
    {node}.dayforcehcm.com/CandidatePortal links name no career site code;
    they redirect here, and the page reader resolves them by that redirect."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != DAYFORCE_HOST:
        return ()
    segments = url_segments(parsed.path)
    culture = _DAYFORCE_DEFAULT_CULTURE
    if segments and _DAYFORCE_CULTURE.fullmatch(segments[0]):
        culture, segments = segments[0], segments[1:]
    if len(segments) < 2 or segments[0] in _DAYFORCE_NOT_CLIENTS:
        return ()
    client, site = segments[0], segments[1]
    return (Board(f"https://{DAYFORCE_HOST}/{culture}/{client}/{site}", client),)


def _dayforce_places(job: dict) -> list[str | None]:
    places = [loc.get("formattedAddress") for loc in job.get("postingLocations") or []]
    return [*places, "Remote" if job.get("hasVirtualLocation") else None]


def read_dayforce(url: str, company: str) -> list[JobPosting]:
    """GET https://jobs.dayforcehcm.com/api/auth/csrf, then
    POST https://jobs.dayforcehcm.com/api/geo/{client}/jobposting/search

    The careers site's own search. A POST without the site's CSRF token in
    `X-CSRF-TOKEN` (and its cookie) is a 403. Pages are 25 postings at
    `paginationStart`, whatever page size the body names (pageSize,
    paginationSize, count and limit were ignored), each states `maxCount`, and a page past the end is
    empty; every row carries the posting's whole text. A client or career
    site code that does not exist answers 404 (2026-11-28). A board whose
    count reaches the search's window cannot be read whole and is partial.
    """
    board = DAYFORCE_BOARD.fullmatch(urlparse(url).path)
    if not board:
        raise ValueError(f"not a Dayforce careers site: {url}")
    culture, client, site = board.groups()
    csrf = paced_get(f"https://{DAYFORCE_HOST}/api/auth/csrf")
    csrf.raise_for_status()
    token = csrf.json()["csrfToken"]
    seen: dict[str, JobPosting] = {}
    stated = 0
    start = 0
    while True:
        resp = paced_post(
            f"https://{DAYFORCE_HOST}/api/geo/{client}/jobposting/search",
            json={
                "clientNamespace": client,
                "jobBoardCode": site,
                "cultureCode": culture,
                "distanceUnit": 0,
                "paginationStart": start,
            },
            headers={"X-CSRF-TOKEN": token},
        )
        resp.raise_for_status()
        data = resp.json()
        rows = data.get("jobPostings") or []
        stated = max(stated, int(data["maxCount"]))
        for j in rows:
            title = j.get("jobTitle")
            places = _dayforce_places(j)
            p = posting_from_listing(
                company,
                title,
                places,
                f"https://{DAYFORCE_HOST}/{culture}/{client}/{site}/jobs/{j['jobPostingId']}"
                if j.get("jobPostingId")
                else None,
                iso_posted_timestamp(j.get("postingStartTimestampUTC")),
                raw=j,
                description=join_posting_sections(
                    title,
                    "; ".join(x for x in places if x),
                    clean_html(j.get("jobDescription") or ""),
                ),
            )
            if p:
                seen.setdefault(p.url, p)
        start += len(rows)
        if not rows or start >= stated:
            break
    postings = list(seen.values())
    if len(postings) < stated or stated >= _DAYFORCE_WINDOW:
        raise PartialPull(postings)
    return postings
