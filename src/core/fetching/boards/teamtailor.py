"""Fetch listings from the Teamtailor board format."""

from __future__ import annotations

import re
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    location_label,
    paced_get,
    parse_board_xml,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

_TT = "{https://teamtailor.com/locations}"
_TT_NAMESPACE = b'xmlns:tt="https://teamtailor.com/locations"'


def _xml_root_end(raw: bytes) -> int:
    """Where the root element's start tag ends: its namespace declarations
    are inside it."""
    start = raw.find(b"<rss")
    return raw.find(b">", start) + 1 if start >= 0 else 0


def read_teamtailor(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.teamtailor.com/jobs.rss

    One RSS document of every published posting with its whole text and
    date, served the same at {careers host}/jobs.rss for a career site on the
    employer's own domain. It takes no paging (page=2 answered the first page again) and
    states no count; it held the careers page's postings one for one on
    Oatly (20), Polestar (13), Teamtailor (17) and RoadSync (2) on
    2026-11-01. A tenant that does not exist answers 404.
    """
    resp = paced_get(url, headers={"Accept": "application/rss+xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    # Every Teamtailor feed declares its locations namespace on the root
    # (Polestar, RoadSync, careers.wearegap.com: 2026-11-28); an employer's
    # /jobs.rss that does not is some other site's feed, not a board.
    if root.tag != "rss" or _TT_NAMESPACE not in resp.content[: _xml_root_end(resp.content)]:
        raise ValueError(f"not a Teamtailor feed: {resp.content[:200]!r}")
    out: list[JobPosting] = []
    for item in root.iterfind("./channel/item"):
        title = item.findtext("title")
        places = [
            loc.findtext(f"{_TT}name")
            or location_label(
                {"city": loc.findtext(f"{_TT}city"), "country": loc.findtext(f"{_TT}country")}
            )
            for loc in item.iterfind(f"{_TT}locations/{_TT}location")
        ]
        pub = item.findtext("pubDate")
        p = posting_from_listing(
            company,
            title,
            places,
            item.findtext("link"),
            int(parsedate_to_datetime(pub).timestamp()) if pub else 0,
            raw={
                "guid": item.findtext("guid"),
                "pubDate": pub,
                "remoteStatus": item.findtext("remoteStatus"),
                "department": item.findtext(f"{_TT}department"),
                "locations": places,
            },
            description=join_posting_sections(
                title, "; ".join(places), clean_html(item.findtext("description") or "")
            ),
        )
        if p:
            out.append(p)
    return out


TEAMTAILOR_DOMAIN = "teamtailor.com"
TEAMTAILOR_FEED = "/jobs.rss"
# A tenant outside the EU is served under a region label: acme.na.teamtailor.com.
_TEAMTAILOR_REGIONS = frozenset({"na"})
# Teamtailor's own labels beside the common ones: tt.teamtailor.com redirects
# to its marketing site (2026-11-28).
_TEAMTAILOR_OWN = PLATFORM_LABELS | {"tt"}


def teamtailor_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the Teamtailor tenant host a page is served from. The
    app.teamtailor.com dashboard and the marketing site are not a tenant."""
    host = urlparse(url).netloc.lower()
    labels = host.removesuffix(f".{TEAMTAILOR_DOMAIN}").split(".")
    if host == TEAMTAILOR_DOMAIN or not host.endswith(f".{TEAMTAILOR_DOMAIN}"):
        return ()
    if len(labels) == 2 and labels[1] in _TEAMTAILOR_REGIONS:
        labels = labels[:1]
    if len(labels) != 1 or labels[0] in _TEAMTAILOR_OWN:
        return ()
    return (Board(f"https://{host}{TEAMTAILOR_FEED}", labels[0]),)


# A career site on the employer's own domain names no tenant host, but it
# loads its assets from Teamtailor's CDN and serves the tenant's feed at its
# own /jobs.rss, which its head links (careers.wearegap.com,
# careers.digitalhumans.com, 2026-11-28).
_TEAMTAILOR_CDN = "teamtailor-cdn.com"
_TEAMTAILOR_FEED_LINK = re.compile(
    r"""<link[^>]+type=["']application/rss\+xml["'][^>]*>""", re.IGNORECASE
)
_HREF = re.compile(r"""href=["']([^"']+)["']""", re.IGNORECASE)


def teamtailor_board_on_page(url: str, text: str) -> tuple[Board, ...]:
    """The feed a Teamtailor career site on the employer's own domain links."""
    if _TEAMTAILOR_CDN not in text:
        return ()
    boards: list[Board] = []
    for link in _TEAMTAILOR_FEED_LINK.finditer(text):
        href = _HREF.search(link.group(0))
        feed = urlparse(urljoin(url, href.group(1))) if href else None
        if feed and feed.scheme in ("http", "https") and feed.path == TEAMTAILOR_FEED:
            host = feed.netloc.lower()
            boards.append(Board(f"https://{host}{TEAMTAILOR_FEED}", host))
    return tuple(boards)
