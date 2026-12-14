"""Fetch listings from the Oleeo (tal.net) job board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    iso_posted_timestamp,
    paced_get,
    parse_board_xml,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

OLEEO_DOMAIN = "tal.net"
# A job board's Atom feed. The segments before `candidate` (language,
# device, app centre, brand, a page token) are the site's own and vary by
# link; the board is the vacancy list's number.
OLEEO_FEED = re.compile(r"/vx/(?:[^/]+/)*candidate/jobboard/vacancy/(\d+)/feed", re.IGNORECASE)
# Any page of a board: its feed, its search list (`/adv/`) or the list's page.
_OLEEO_BOARD = re.compile(
    r"/vx/((?:[^/]+/)*)candidate/jobboard/vacancy/(\d+)(?:/adv|/feed)?/?", re.IGNORECASE
)
# Segments a link carries that name a session's page, not the board: the
# language and a page token (`xf-4529f9c669c1`).
_OLEEO_PAGE_SEGMENT = re.compile(r"(?:lang-[A-Za-z-]+|xf-[0-9a-f]+)", re.IGNORECASE)
_ATOM = "{http://www.w3.org/2005/Atom}"
# The feed labels each field it carries, `City:Tulsa`; these are places.
_PLACE_LABELS = ("location", "city", "state", "county", "country")


def oleeo_tenant(host: str) -> str | None:
    """The tenant an Oleeo host names, `pcctalentacquisitionportal` of
    pcctalentacquisitionportal.tal.net."""
    return tenant_label(host, OLEEO_DOMAIN, PLATFORM_LABELS)


def _list_url(url: str) -> str:
    """The search list of the board a feed URL names."""
    return url.removesuffix("feed") + "adv/"


def _stated_count(url: str) -> int:
    """The number of rows the board's search list says match, read off its
    first page. The page must be the feed's own board: its RSS link names
    the same vacancy list. A page that is neither a count nor the board's
    "no active opportunities" notice (Oleeo's captcha, "Quick Check
    Needed", which nine finance tenants answered on 2026-11-01) fails the
    pull."""
    resp = paced_get(_list_url(url))
    resp.raise_for_status()
    page = BeautifulSoup(resp.text, "html.parser")
    rss = page.find("a", id="latest_opportunities_rss")
    feed = OLEEO_FEED.search(urlparse(str(rss.get("href") or "")).path) if rss else None
    board = OLEEO_FEED.search(urlparse(url).path)
    if feed is None or board is None or feed.group(1) != board.group(1):
        raise ValueError(f"{_list_url(url)} is not the search list of {url}")
    if page.find(id="no_results_message"):
        return 0
    meta = page.find(class_="results_meta")
    count = re.search(r"\d[\d,]*", meta.get_text(" ")) if meta else None
    if count is None:
        raise ValueError(f"{_list_url(url)} states no count")
    return int(count.group(0).replace(",", ""))


def _fields(entry) -> dict[str, str]:
    """The labelled fields an entry's content carries, `City:Tulsa` as
    {"City": "Tulsa"}; a tenant that configures none carries none."""
    content = entry.find(f"{_ATOM}content")
    if content is None:
        return {}
    fields: dict[str, str] = {}
    for line in "".join(content.itertext()).splitlines():
        label, sep, value = line.partition(":")
        if sep and label.strip() and value.strip():
            fields.setdefault(label.strip(), value.strip())
    return fields


def read_oleeo(url: str, company: str) -> list[JobPosting]:
    """GET https://<tenant>.tal.net/vx/.../candidate/jobboard/vacancy/<n>/feed

    One Atom document of every opportunity the board lists, unpaged, each
    with its title, link, publication date and whatever fields the tenant
    shows in its list (Precision Castparts: City and State). It states no
    count, so the pull reads the count the board's search list states
    (`.../vacancy/<n>/adv/`) and is complete only when the feed holds that
    many entries. The count is of rows, not postings: four of Precision
    Castparts' opportunities are listed twice, identical, in both the feed
    and the list, so 858 rows matched 858 entries and folded to 854
    postings (2026-12-13). Rows name no employer and carry no text; the
    posting page is server rendered and the static tier reads it whole.
    """
    parsed = urlparse(url)
    if oleeo_tenant(parsed.netloc) is None or not OLEEO_FEED.fullmatch(parsed.path):
        raise ValueError(f"{url} names no Oleeo job board feed")
    resp = paced_get(url, headers={"Accept": "application/atom+xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    if root.tag != f"{_ATOM}feed":
        raise ValueError(f"not an Atom feed: {resp.content[:200]!r}")
    entries = root.findall(f"{_ATOM}entry")
    seen: dict[str, JobPosting] = {}
    for entry in entries:
        fields = _fields(entry)
        places = [v for k, v in fields.items() if any(p in k.lower() for p in _PLACE_LABELS)]
        posting = posting_from_listing(
            company,
            entry.findtext(f"{_ATOM}title"),
            [", ".join(places)],
            entry.findtext(f"{_ATOM}id"),
            iso_posted_timestamp(entry.findtext(f"{_ATOM}published")),
            raw={"updated": entry.findtext(f"{_ATOM}updated"), **fields},
        )
        if posting:
            seen[posting.url] = posting
    postings = list(seen.values())
    if len(entries) != _stated_count(url):
        raise PartialPull(postings)
    return postings


def oleeo_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the job board an Oleeo feed, list or list page names,
    without the language and page token a link carries."""
    parsed = urlparse(url)
    tenant = oleeo_tenant(parsed.netloc)
    match = _OLEEO_BOARD.fullmatch(parsed.path)
    if tenant is None or match is None:
        return ()
    prefix, board = match.groups()
    segments = [s for s in prefix.split("/") if s and not _OLEEO_PAGE_SEGMENT.fullmatch(s)]
    path = "/".join(["/vx", *segments, f"candidate/jobboard/vacancy/{board}/feed"])
    return (Board(f"https://{tenant}.{OLEEO_DOMAIN}{path}", tenant),)
