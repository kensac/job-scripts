"""Fetch listings from the Radancy (TalentBrew) board format."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import PartialPull, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

# The search call a Radancy career site's page makes, on the employer's own
# host and under the site's language where it has one (/en at Coca-Cola
# Europacific Partners and Moody's).
RADANCY_SEARCH = re.compile(r"(?:/[a-z]{2}(?:-[a-z]{2})?)?/search-jobs/results")
# A posting: /[<language>/]job/<city>/<title>/<organization id>/<job id>.
_RADANCY_JOB = re.compile(r"(?:/[a-z]{2}(?:-[a-z]{2})?)?/job/[^/]+/[^/]+/\d+/\d+")
# 1,000 rows a page read UnitedHealth Group's 6,428 postings in seven pages
# that held every one, twice (2026-12-13); a site answered 10,000 whole.
_RADANCY_PAGE = 1000


def read_radancy(url: str, company: str) -> list[JobPosting]:
    """GET https://{employer host}[/{language}]/search-jobs/results

    The search the site's own results module calls. It answers JSON whose
    `results` is the list's HTML, with the count and page count on its
    `#search-results` section. `data-total-results` adds the site's content
    pages to the postings (Arm: 513, of which 393 postings, 2026-12-13), so
    the count is `data-total-job-results`. Without `SearchResultsModuleName`
    the call answers no section at all. Pages are read to the page count
    the first page states, and a pull holding fewer distinct postings than
    the count is partial. Rows carry no company and no text; the posting
    page is server-rendered with JobPosting JSON-LD, so the static tier
    reads it. A row's date, where a template shows one, is written in the
    site's locale and is not read.
    """
    seen: dict[str, JobPosting] = {}
    stated = 0
    pages = 1
    page = 1
    while page <= pages:
        resp = paced_get(
            url,
            params={
                "CurrentPage": page,
                "RecordsPerPage": _RADANCY_PAGE,
                "SearchResultsModuleName": "Search Results",
            },
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.json()["results"], "html.parser")
        section = soup.select_one("#search-results[data-total-job-results][data-total-pages]")
        # A site that answers the call with anything else is not a Radancy
        # search, and reading it as an empty one would retire the board.
        if section is None:
            raise ValueError(f"{url} answered no Radancy search results")
        if page == 1:
            stated = int(str(section["data-total-job-results"]))
            pages = int(str(section["data-total-pages"]))
        for link in soup.select("a[href]"):
            href = urljoin(url, str(link["href"]))
            if not _RADANCY_JOB.fullmatch(urlparse(href).path):
                continue
            posting = posting_from_listing(
                company, _radancy_title(link), _radancy_places(link), href, 0
            )
            if posting and posting.url not in seen:
                seen[posting.url] = posting
        page += 1
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


def _radancy_title(link: Tag) -> str:
    """The title a row shows: a heading inside its link (Intuit, UnitedHealth
    Group, Charter, Moody's) or a `jobtitle` span beside the place (Coca-Cola
    Europacific Partners), else the link's own text (Arm, and Jack Henry,
    whose link sits inside the heading)."""
    title = link.select_one("h2, h3, .jobtitle")
    return " ".join((title or link).get_text(" ").split())


def _radancy_places(link: Tag) -> list[str]:
    """The places a row names, from its `job-location` spans (Arm's is
    `location`). Jack Henry labels them in bold, "Location:" and
    "Additional Locations:", the second a list joined by semicolons."""
    row = link.find_parent("li") or link
    places: list[str] = []
    for span in row.select(".job-location, .location"):
        for label in span.find_all(["b", "strong"]):
            label.decompose()
        places += [" ".join(p.split()) for p in span.get_text(" ").split(";")]
    return list(dict.fromkeys(p for p in places if p))
