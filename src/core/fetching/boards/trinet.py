"""Fetch listings from the TriNet Hire board format."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from core.fetching.boards.common import Board, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

TRINET_HOST = "app.trinethire.com"
# A company is named by its number; the name after it is decoration that
# the server ignores (/companies/14148-wrongname/jobs and /companies/14148/jobs
# served SociallyIn's board, 2026-11-28), so the listings URL keeps the number
# alone and one board has one URL.
TRINET_BOARD = re.compile(r"/companies/(\d+)/jobs")
_TRINET_COMPANY = re.compile(r"/companies/(\d+)(?:-[^/]*)?(?:/|$)")
# What the board says when it lists nothing, so an empty board is told from
# a page whose layout no longer reads.
_TRINET_EMPTY = "no-job"


def trinet_board_of(url: str) -> tuple[Board, ...]:
    """The board any page under a TriNet Hire company belongs to: its jobs
    page, a posting, the embed (/jobs/embed)."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != TRINET_HOST:
        return ()
    found = _TRINET_COMPANY.match(parsed.path)
    if not found:
        return ()
    company = found.group(1)
    return (Board(f"https://{TRINET_HOST}/companies/{company}/jobs", company),)


def read_trinet(url: str, company: str) -> list[JobPosting]:
    """GET https://app.trinethire.com/companies/{company number}/jobs

    The careers page is one server-rendered table of every open posting,
    grouped under department separator rows: a link, title, type and place
    per posting, no text, no date, no count and no paging. Measured
    2026-11-28: Precor 16, Curative 16, ADAY 11, SESI 6, Canix 0. An empty
    board renders one `no-job` row; a page with neither fails the pull. A
    company that does not exist answers 404. The posting page is server
    rendered, so the static tier reads its text.
    """
    resp = paced_get(url, headers={"Accept": "text/html"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.select_one("table.job-list tbody")
    if table is None:
        raise ValueError(f"no TriNet Hire job table on {url}")
    out: list[JobPosting] = []
    department = ""
    for row in table.find_all("tr"):
        classes = row.get("class") or []
        if "separator" in classes:
            department = row.get_text(" ", strip=True)
            continue
        link = row.find("a", href=True)
        if "job" not in classes or link is None:
            continue
        kind = row.find("td", class_="type")
        place = row.find("td", class_="location")
        places = [place.get_text(" ", strip=True)] if place else []
        p = posting_from_listing(
            company,
            link.get_text(" ", strip=True),
            places,
            urljoin(f"https://{TRINET_HOST}/", str(link["href"])),
            0,
            raw={
                "department": department,
                "type": kind.get_text(" ", strip=True) if kind else "",
                "location": places[0] if places else "",
            },
        )
        if p:
            out.append(p)
    if not out and not table.find("tr", class_=_TRINET_EMPTY):
        raise ValueError(f"no TriNet Hire postings and no empty-board row on {url}")
    return out
