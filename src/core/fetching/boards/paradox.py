"""Fetch listings from the Paradox career site board format."""

from __future__ import annotations

import json
import math
import re
from urllib.parse import urljoin, urlparse

from core.fetching.boards.common import Board, PartialPull, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

# The list's first page, which is how a listings URL names the site. The
# site's own search call (/api/get-jobs) answers 403 to anything but its
# page, so the list is read from the server-rendered pages.
PARADOX_FIRST_PAGE = "/jobs/page/1"
# The state the server renders into every page: the search's parameters as
# the site applied them, the count, and the page's rows.
_PRELOAD = re.compile(r"window\.__PRELOAD_STATE__\s*=\s*(\{.*?\});?\s*\n", re.S)
# Asked for; a site applies its own cap and echoes the size it used (FedEx
# 100, Darden's support center 10, 2026-12-13).
_PARADOX_PAGE = 100
# Title order holds still while the list is walked. The default, most
# recent first, moved under a walk of FedEx and served 13 postings twice.
_PARADOX_ORDER = {"sort_by": "title", "sort_order": "asc"}


def read_paradox(url: str, company: str) -> list[JobPosting]:
    """GET https://{employer host}/jobs/page/{n}?page_size=100&sort_by=title&sort_order=asc

    A Paradox career site (assets on cdn.sites.<tenant>.paradox.ai) renders
    each page of its list on the server, with the search's state in
    `window.__PRELOAD_STATE__`: `jobSearch.totalJob`, the parameters the site
    applied (its own page size cap among them) and the page's `jobs`. The
    walk reads every page the first page's count and size imply, in title
    order.

    The count is the search index's, and a page serves the index's slice of
    it less the postings the site will not show: FedEx stated 3,015 and its
    31 pages served 2,985, every page short by zero to fourteen, the same
    2,985 on two walks, and its sitemap named 2,987 postings, the 2,985 and
    two its pages did not list (2026-12-13). So completeness is the walk,
    not the count: a pull that read every implied page, found rows on each,
    and met no posting twice is complete, and anything else is partial.
    Rows carry title, places and the posting's path; the posting page is
    server-rendered with JobPosting JSON-LD, so the static tier reads it.
    """
    origin = _origin(url)
    seen: dict[str, JobPosting] = {}
    pages: int | None = None
    page = 1
    incomplete = False
    while pages is None or page <= pages:
        search = _search(f"{origin}/jobs/page/{page}", page)
        rows = search.get("jobs") or []
        if pages is None:
            stated = int(search["totalJob"])
            size = int((search.get("params") or {}).get("page_size") or _PARADOX_PAGE)
            pages = math.ceil(stated / size)
        fresh = [p for p in (_posting(origin, row, company) for row in rows) if p]
        incomplete |= not rows and page <= pages
        incomplete |= len(fresh) < len(rows) or any(p.url in seen for p in fresh)
        seen.update((p.url, p) for p in fresh)
        page += 1
    postings = list(seen.values())
    if incomplete:
        raise PartialPull(postings)
    return postings


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme or 'https'}://{parsed.netloc}"


def _search(page_url: str, page: int) -> dict:
    """The search state a page renders; a page without it is not a Paradox
    career site's, and fails the pull."""
    resp = paced_get(page_url, params={"page_size": _PARADOX_PAGE, **_PARADOX_ORDER})
    resp.raise_for_status()
    match = _PRELOAD.search(resp.text)
    search = json.loads(match.group(1)).get("jobSearch") if match else None
    if not isinstance(search, dict) or (page == 1 and "totalJob" not in search):
        raise ValueError(f"{page_url} renders no Paradox job search")
    return search


def _posting(origin: str, row: dict, company: str) -> JobPosting | None:
    path = row.get("originalURL")
    return posting_from_listing(
        company,
        row.get("title"),
        [_place(loc) for loc in row.get("locations") or []],
        urljoin(f"{origin}/", path) if path else None,
        0,
        raw=row,
    )


def _place(location: dict) -> str:
    return ", ".join(
        part
        for part in (
            location.get("city"),
            location.get("stateAbbr") or location.get("state"),
            location.get("country"),
        )
        if part
    )


PARADOX_DOMAIN = "paradox.ai"
# The bundle a Paradox career site's pages load from the tenant's asset host,
# cdn.sites.<tenant>.paradox.ai/<tenant>-prod-careersites/ (careers.fedex.com,
# dardenrscjobs.recruiting.com, 2026-12-14). The asset host and the tenant's
# own <tenant>.paradox.ai, a sign-in page for its recruiters, name no career
# site: only a page that loads the bundle is one.
_PARADOX_BUNDLE = re.compile(
    r"cdn\.sites\.([a-z0-9-]+)\.paradox\.ai/[a-z0-9-]+-careersites/", re.IGNORECASE
)


def paradox_board_on_page(url: str, text: str) -> tuple[Board, ...]:
    """The list of the Paradox career site a page is on: a page that loads
    Paradox's career site bundle is served by it, on the page's own host."""
    bundle = _PARADOX_BUNDLE.search(text)
    host = urlparse(url).netloc.lower()
    if bundle is None or not host or host.endswith(f".{PARADOX_DOMAIN}"):
        return ()
    return (Board(f"https://{host}{PARADOX_FIRST_PAGE}", bundle.group(1).lower()),)
