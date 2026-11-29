"""Fetch listings from the Paycom board format."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    paced_post,
    posting_from_listing,
    query_value,
)
from core.fetching.posting import JobPosting

PAYCOM_HOST = "www.paycomonline.net"
# The careers page a client's board is served on, keyed by its client key:
# 32 hex digits, the same key every older form of the page names in its
# `clientkey` parameter, which redirects here.
_PAYCOM_KEY = r"[0-9A-Fa-f]{32}"
PAYCOM_BOARD = re.compile(rf"/v4/ats/web\.php/portal/({_PAYCOM_KEY})/career-page")
_PAYCOM_PORTAL = re.compile(rf"/v4/ats/web\.php/portal/({_PAYCOM_KEY})(?:/|$)")
# The page hands its script the session token and the search service in one
# object literal on one line.
_PAYCOM_CONFIG = re.compile(r"var configsFromHost = (\{.*?\});\s*$", re.MULTILINE)
# The search service is Paycom's own; a page naming any other host is not a
# Paycom page.
_PAYCOM_SERVICE = ".paycomonline.net"
# take=1000 answered all 97 of RealManage's postings, and 40-row pages walked
# them as 40, 40 and 17 (2026-11-28); no cap below 1,000 was found, so a
# page of 100 reads most boards in one call.
_PAYCOM_PAGE = 100
# The search the careers page runs with no filter set.
_PAYCOM_FILTERS = {
    "distanceFrom": 0,
    "workEnvironments": [],
    "positionTypes": [],
    "educationLevels": [],
    "categories": [],
    "travelTypes": [],
    "shiftTypes": [],
    "otherFilters": [],
    "keywordSearchText": "",
    "location": "",
    "sortOption": "",
}


def paycom_board_of(url: str) -> tuple[Board, ...]:
    """The board a Paycom careers page, posting or older `jobs?clientkey=`
    link belongs to."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in (PAYCOM_HOST, PAYCOM_HOST.removeprefix("www.")):
        return ()
    portal = _PAYCOM_PORTAL.match(parsed.path)
    key = portal.group(1) if portal else query_value(parsed.query, "clientkey")
    if not re.fullmatch(_PAYCOM_KEY, key):
        return ()
    key = key.upper()
    return (Board(f"https://{PAYCOM_HOST}/v4/ats/web.php/portal/{key}/career-page", key),)


def read_paycom(url: str, company: str) -> list[JobPosting]:
    """GET https://www.paycomonline.net/v4/ats/web.php/portal/{client key}/career-page,
    then POST {service}/api/ats/job-posting-previews/search

    The careers page is a script shell that carries a session token and the
    search service's address; the search answers with that token as its
    Authorization and 401 without it. Every page states
    `jobPostingPreviewsCount` and a page past the end is empty. Rows carry
    the first 150 characters of the text, which is not kept as the text; the
    posting page serves the whole text as JobPosting JSON-LD, so the static
    tier reads it. A client key
    Paycom does not know answers a 132-byte page with no token, which fails
    the pull (2026-11-28).
    """
    key = PAYCOM_BOARD.fullmatch(urlparse(url).path)
    if not key:
        raise ValueError(f"not a Paycom careers page: {url}")
    page = paced_get(url, headers={"Accept": "text/html"})
    page.raise_for_status()
    found = _PAYCOM_CONFIG.search(page.text)
    if not found:
        raise ValueError(f"no Paycom session on {url}")
    config = json.loads(found.group(1))
    service = json.loads(config["libConfig"])["atsPortalMantleServiceUrl"].rstrip("/")
    if not urlparse(service).netloc.endswith(_PAYCOM_SERVICE):
        raise ValueError(f"{url} names a search service off Paycom: {service}")
    origin = f"https://{PAYCOM_HOST}/v4/ats/web.php/portal/{key.group(1)}"
    seen: dict[str, JobPosting] = {}
    stated = 0
    skip = 0
    while True:
        resp = paced_post(
            f"{service}/api/ats/job-posting-previews/search",
            json={"skip": skip, "take": _PAYCOM_PAGE, "filtersForQuery": _PAYCOM_FILTERS},
            headers={"Authorization": config["sessionJWT"]},
        )
        resp.raise_for_status()
        data = resp.json()
        rows = data["jobPostingPreviews"]
        stated = max(stated, int(data["jobPostingPreviewsCount"]))
        for j in rows:
            p = posting_from_listing(
                company,
                j.get("jobTitle"),
                [j.get("locations"), "Remote" if j.get("remoteType") else None],
                f"{origin}/jobs/{j['jobId']}" if j.get("jobId") else None,
                0,
                raw=j,
            )
            if p:
                seen.setdefault(p.url, p)
        skip += len(rows)
        if not rows or skip >= stated:
            break
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings
