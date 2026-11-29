"""Fetch listings from the Teamtailor board format."""

from __future__ import annotations

from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from core.fetching.ats import clean_html, join
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    _get,
    _xml,
    location_label,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

_TT = "{https://teamtailor.com/locations}"


def _teamtailor(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.teamtailor.com/jobs.rss

    One RSS document of every published posting with its whole text and
    date. It takes no paging (page=2 answered the first page again) and
    states no count; it held the careers page's postings one for one on
    Oatly (20), Polestar (13), Teamtailor (17) and RoadSync (2) on
    2026-11-01. A tenant that does not exist answers 404.
    """
    resp = _get(url, headers={"Accept": "application/rss+xml"})
    resp.raise_for_status()
    root = _xml(resp.content)
    if root.tag != "rss":
        raise ValueError(f"not an RSS feed: {resp.content[:200]!r}")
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
            description=join(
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
