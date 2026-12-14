"""Fetch listings from EOG Resources' careers portal."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from core.fetching.boards.common import paced_get, posting_from_listing
from core.fetching.boards.dates import month_first_date
from core.fetching.posting import JobPosting

EOG_HOST = "careers.eogresources.com"
# Lower case: IIS answers the path in any case, and the page links it both ways.
EOG_SEARCH = "/process_jobsearch.asp"
# A row links its posting as jobdetails.asp?jo_num=<n>&apply=yes&; the
# posting is the same page without the flag.
_EOG_POSTING = re.compile(r"jo_num=(\d+)")
_EOG_POSTED = re.compile(r"Posted\s+(\d{1,2}/\d{1,2}/\d{4})")


def read_eog(url: str, company: str) -> list[JobPosting]:
    """GET https://careers.eogresources.com/process_jobsearch.asp

    The portal's search with no criteria, one page of every opening with its
    title, place and posted date (month first). It states no count and has
    no paging. On 2026-12-13 it listed 45 openings, and the portal's
    advanced search, asked once per state (CO 6, ND 1, OH 4, TX 34) and once
    per employment status (regular 37, temporary 8), named exactly those 45
    both ways, so the page is the whole board and a pull is authoritative.

    The page always holds the results section; an empty search leaves it
    without rows. A page without the section is not the portal's search, and
    fails the pull rather than reading as an empty board. Posting pages are
    server rendered whole, so the static tier reads them.
    """
    resp = paced_get(url, headers={"Accept": "text/html"})
    resp.raise_for_status()
    results = BeautifulSoup(resp.text, "html.parser").select_one("div.featured-jobs")
    if results is None:
        raise ValueError(f"{url} answered no EOG search results")
    seen: dict[str, JobPosting] = {}
    for row in results.select("div.list-group-item"):
        link = row.select_one("a.coloredlink[href]")
        number = _EOG_POSTING.search(str(link["href"])) if link else None
        if link is None or number is None:
            continue
        lines = [" ".join(div.get_text(" ").split()) for div in row.select("div.thinrow")]
        posted = next((m.group(1) for line in lines if (m := _EOG_POSTED.fullmatch(line))), None)
        posting = posting_from_listing(
            company,
            link.get_text(" ", strip=True),
            [line for line in lines if not _EOG_POSTED.fullmatch(line)],
            urljoin(url, f"jobdetails.asp?jo_num={number.group(1)}"),
            month_first_date(posted),
            raw={"jo_num": number.group(1), "posted": posted},
        )
        if posting and posting.url not in seen:
            seen[posting.url] = posting
    return list(seen.values())
