"""Fetch listings from the SelectMinds (Oracle Taleo Social Sourcing) board format."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

# A tenant's site is <tenant>.referrals.selectminds.com.
SELECTMINDS_DOMAIN = "referrals.selectminds.com"
# The search page every visit starts from. It redirects to a search of its
# own, /jobs/search/<search id>, which names the id it pages by.
SELECTMINDS_SEARCH = "/jobs/search"
# A row's place is its first location, followed by "and 5 additional
# locations" where it has more; only the posting page names the rest.
_SELECTMINDS_MORE_PLACES = re.compile(r"\s+and \d+ additional locations?$")


def read_selectminds(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.referrals.selectminds.com/jobs/search

    The search page is server rendered: the first ten rows, the count
    (`.total_results`), the page count (`#jPaginateNumPages`, written
    "15.0") and the search's id (`data-jsid` on the results). The page
    creates a new search on every visit, so a pull reads the id its own
    first page names and walks `/jobs/search/<id>/page<N>` to the stated
    page count, as the page's pager does. A pull holding fewer distinct
    postings than the count is partial. Rows carry the title, the posting
    link and the first place; their text is a cut summary and no date, so
    neither is read. The posting page is server rendered (no JSON-LD), with
    its whole text and every place, and the static tier reads it.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    first = _selectminds_results(url, resp.text)
    search_id = str(first["data-jsid"])
    stated = _selectminds_number(first, ".total_results")
    pages = _selectminds_number(first, "#jPaginateNumPages")
    seen: dict[str, JobPosting] = {}
    _selectminds_rows(first, url, company, seen)
    origin = f"https://{urlparse(url).netloc}"
    for page in range(2, pages + 1):
        page_url = f"{origin}{SELECTMINDS_SEARCH}/{search_id}/page{page}"
        resp = paced_get(page_url)
        resp.raise_for_status()
        _selectminds_rows(_selectminds_results(page_url, resp.text), page_url, company, seen)
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


def _selectminds_results(url: str, html: str) -> Tag:
    """The page's results area. A page without it is not a SelectMinds
    search, and reading it as an empty one would retire the board."""
    soup = BeautifulSoup(html, "html.parser")
    results = soup.select_one(".jResultsContent[data-jsid]")
    if results is None or results.select_one(".total_results") is None:
        raise ValueError(f"{url} answered no SelectMinds search results")
    return results


def _selectminds_number(results: Tag, selector: str) -> int:
    """A count the results area states, written as an integer or "15.0"."""
    found = results.select_one(selector)
    if found is None:
        raise ValueError(f"the SelectMinds results state no {selector}")
    return int(float(found.get_text().strip().replace(",", "")))


def _selectminds_rows(results: Tag, url: str, company: str, seen: dict[str, JobPosting]) -> None:
    for row in results.select(".job_list_row"):
        link = row.select_one("a.job_link[href]")
        if link is None:
            continue
        place = row.select_one(".location")
        posting = posting_from_listing(
            company,
            " ".join(link.get_text(" ").split()),
            [_SELECTMINDS_MORE_PLACES.sub("", " ".join(place.get_text(" ").split()))]
            if place
            else [],
            urljoin(url, str(link["href"])),
            0,
        )
        if posting:
            seen.setdefault(posting.url, posting)


def selectminds_board_of(url: str) -> tuple[Board, ...]:
    """The search on the SelectMinds tenant host a page or posting is on."""
    tenant = tenant_label(urlparse(url).netloc, SELECTMINDS_DOMAIN, PLATFORM_LABELS)
    if not tenant:
        return ()
    return (Board(f"https://{tenant}.{SELECTMINDS_DOMAIN}{SELECTMINDS_SEARCH}", tenant),)
