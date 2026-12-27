"""Fetch listings from the SmartRecruiters board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    iso_posted_timestamp,
    location_label,
    paced_get,
    posting_from_listing,
    url_segments,
    with_query_parameters,
)
from core.fetching.posting import JobPosting

# SmartRecruiters' public postings API pages 100 at a time whatever limit is
# asked for; measured on BoschGroup, 4,813 postings, 2026-09-05.
_SMARTRECRUITERS_PAGE = 100


def read_smartrecruiters(url: str, company: str) -> list[JobPosting]:
    """GET https://api.smartrecruiters.com/v1/companies/{id}/postings

    Names the company on every row. The posting's text is one more call per
    row, which the resolver in core/fetching/ats/ makes when text is needed.
    Pages are read by offset, so a posting opened or closed mid-pull moves
    the rows under the walk; a pull holding fewer distinct postings than the
    first page's `totalFound` is partial.
    """
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    offset = 0
    while True:
        resp = paced_get(
            with_query_parameters(url, limit=str(_SMARTRECRUITERS_PAGE), offset=str(offset)),
        )
        resp.raise_for_status()
        data = resp.json()
        page = data.get("content") or []
        for j in page:
            org = j.get("company") or {}
            loc = j.get("location") or {}
            p = posting_from_listing(
                org.get("name") or company,
                j.get("name"),
                [loc.get("fullLocation") or location_label(loc)],
                f"https://jobs.smartrecruiters.com/{org['identifier']}/{j['id']}"
                if org.get("identifier") and j.get("id")
                else None,
                iso_posted_timestamp(j.get("releasedDate")),
                raw=j,
            )
            if p:
                seen[p.url] = p
        if stated is None:
            stated = int(data.get("totalFound") or 0)
        offset += len(page)
        if not page or offset >= stated:
            break
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


SMARTRECRUITERS_API = "api.smartrecruiters.com"
# The hosted board and careers hosts, which name the company in the path.
_SMARTRECRUITERS_PAGES = ("jobs.smartrecruiters.com", "careers.smartrecruiters.com")
# Paths on the board hosts that are SmartRecruiters' own, not a company.
_SMARTRECRUITERS_NOT_COMPANIES = frozenset({"oneclick-ui", "sr-jobs", "ni", "static"})


def smartrecruiters_board_of(url: str) -> tuple[Board, ...]:
    """The company a SmartRecruiters board or posting names."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    segments = url_segments(parsed.path)
    if host == SMARTRECRUITERS_API and segments[:2] == ["v1", "companies"] and len(segments) > 2:
        company = segments[2]
    elif host in _SMARTRECRUITERS_PAGES and segments:
        company = segments[0] if segments[0] not in _SMARTRECRUITERS_NOT_COMPANIES else ""
    else:
        return ()
    if not company:
        return ()
    return (Board(f"https://{SMARTRECRUITERS_API}/v1/companies/{company}/postings", company),)
