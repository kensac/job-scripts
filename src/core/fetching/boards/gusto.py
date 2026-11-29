"""Fetch listings from the Gusto board format."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from core.fetching.boards.common import (
    Board,
    paced_get_stdlib,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

GUSTO_HOST = "jobs.gusto.com"
# A board is /boards/<company slug>-<board uuid>; the slug alone or the uuid
# alone answers 404 (2026-11-28), so the whole segment is the board's name.
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
GUSTO_BOARD = re.compile(rf"/boards/([a-z0-9-]+-{_UUID})")
# A posting page links its board as a relative path, which no absolute URL
# on the page carries.
_GUSTO_BOARD_LINK = re.compile(rf"""href=["'](/boards/[a-z0-9-]+-{_UUID})["']""")
# What the board says when it lists nothing, so an empty board is told from
# a page whose layout no longer reads.
_GUSTO_EMPTY = "There are no open positions currently"


def gusto_board_of(url: str) -> tuple[Board, ...]:
    """The board a jobs.gusto.com board page names. A posting page names
    its board only in its HTML (`gusto_board_on_page`)."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != GUSTO_HOST:
        return ()
    found = GUSTO_BOARD.match(parsed.path.lower())
    if not found:
        return ()
    return (Board(f"https://{GUSTO_HOST}/boards/{found.group(1)}", found.group(1)),)


def gusto_board_on_page(url: str, text: str) -> tuple[Board, ...]:
    """The board a jobs.gusto.com posting page links back to."""
    if urlparse(url).netloc.lower() != GUSTO_HOST:
        return ()
    return tuple(
        board
        for link in dict.fromkeys(_GUSTO_BOARD_LINK.findall(text))
        for board in gusto_board_of(urljoin(url, link))
    )


def read_gusto(url: str, company: str) -> list[JobPosting]:
    """GET https://jobs.gusto.com/boards/{company slug}-{board uuid}

    The board is one server-rendered page of every open posting: a link,
    title, places and pay per posting, no text, no date, no count and no
    paging. Measured 2026-11-28: Maritime Fusion 4, Noble West 1, GUARDIAN
    RFID 1, Foghorn Labs 0. A page that lists no posting and does not say
    the board is empty fails the pull. A board that does not exist answers
    404. The posting page is server rendered, so the static tier reads its
    text.
    """
    # Cloudflare answers `requests` with a 403 challenge and serves stdlib
    # urllib the page (2026-11-28), as Workday's does.
    resp = paced_get_stdlib(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[JobPosting] = []
    for link in soup.select('li a[href^="/postings/"]'):
        title = link.find("h3")
        lines = [p.get_text("\n", strip=True) for p in link.find_all("p")]
        places = lines[0].split("\n") if lines else []
        terms = " ".join(lines[1].split()) if len(lines) > 1 else ""
        p = posting_from_listing(
            company,
            title.get_text(" ", strip=True) if title else None,
            places,
            urljoin(f"https://{GUSTO_HOST}/", str(link["href"])),
            0,
            raw={"locations": places, "terms": terms},
        )
        if p:
            out.append(p)
    if not out and _GUSTO_EMPTY not in resp.text:
        raise ValueError(f"no Gusto postings and no empty-board notice on {url}")
    return out
