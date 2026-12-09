"""Fetch listings from the JOIN board format."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

# An employer's board is its company page, join.com/companies/<slug>, and
# each posting a page under it.
JOIN_HOST = "join.com"
JOIN_COMPANIES = "companies"
# The company page carries its postings in its page data, five to a page,
# with the page count and total; `?page=` walks the rest (Lightly, six
# postings on two pages, 2026-11-28). The data was Next.js `__NEXT_DATA__`
# until JOIN moved the page to islands, whose data is the
# `island-page-data` script with the same `pageData` (2026-12-08).
_JOIN_DATA = re.compile(r'<script[^>]*\bid="island-page-data"[^>]*>(.*?)</script>', re.DOTALL)
# A posting open anywhere: JOIN's `workplaceType` on a remote posting.
_JOIN_REMOTE = "REMOTE"


def join_board_of(url: str) -> tuple[Board, ...]:
    """The company page a JOIN page or posting belongs to."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in (JOIN_HOST, f"www.{JOIN_HOST}"):
        return ()
    segments = url_segments(parsed.path)
    if len(segments) < 2 or segments[0] != JOIN_COMPANIES:
        return ()
    slug = segments[1].lower()
    return (Board(f"https://{JOIN_HOST}/{JOIN_COMPANIES}/{slug}", slug),)


def _join_page(url: str, page: int) -> dict:
    resp = paced_get(url, params={"page": str(page)} if page > 1 else None)
    resp.raise_for_status()
    found = _JOIN_DATA.search(resp.text)
    if not found:
        raise ValueError(f"not a JOIN company page: {url}")
    jobs = json.loads(found.group(1))["pageData"]["jobs"]
    if not isinstance(jobs.get("items"), list):
        raise ValueError(f"no postings on the JOIN company page: {url}")
    return jobs


def read_join(url: str, company: str) -> list[JobPosting]:
    """GET https://join.com/companies/{slug}?page={n}

    The company page's own data: every published posting, a page at a time,
    with `pagination.pageCount` and `total` on each. The pull is complete
    when it read every page and holds `total` distinct postings, and is
    partial otherwise. Rows carry no text; the posting page has it. An
    unknown company answers 404. The page names the employer as its legal
    entity ("Lightly AG"), so the source names the company.
    """
    first = _join_page(url, 1)
    pagination = first.get("pagination") or {}
    rows = {j.get("id"): j for j in first["items"]}
    for page in range(2, int(pagination.get("pageCount") or 1) + 1):
        rows.update((j.get("id"), j) for j in _join_page(url, page)["items"])
    out: list[JobPosting] = []
    for j in rows.values():
        if not j.get("idParam"):
            continue
        city = j.get("city") or {}
        place = ", ".join(x for x in (city.get("cityName"), city.get("countryName")) if x)
        places = [place, *(["Remote"] if j.get("workplaceType") == _JOIN_REMOTE else [])]
        p = posting_from_listing(
            company,
            j.get("title"),
            places,
            f"{url.rstrip('/')}/{j['idParam']}",
            iso_posted_timestamp(j.get("createdAt")),
            raw=j,
        )
        if p:
            out.append(p)
    if len(rows) != int(pagination.get("total") or 0):
        raise PartialPull(out)
    return out
