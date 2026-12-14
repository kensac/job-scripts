"""Fetch listings from the Taleo Business Edition board format."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlencode, urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    PartialPull,
    location_label,
    paced_get,
    parse_board_xml,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

# Every Taleo Business Edition data center serves its instances on its own
# host under tbe.taleo.net (phe, phg, chj, tre, ...); the tenant lives in the
# query (`org`, and `cws`, the career site), never in the host or path.
TBE_DOMAIN = ".tbe.taleo.net"
# The career site's RSS feed, under the instance the tenant is on (phe03).
TBE_FEED = re.compile(r"/([a-z]+\d+)/ats/servlet/Rss")
# Any page of a career site: the search, a posting, and the older .jsp
# pages that redirect to them (requisition.jsp, searchResults.jsp).
_TBE_CAREERS = re.compile(r"/([a-z]+\d+)/ats/(?:careers/|servlet/Rss$)")
# A posting, as the feed links it and as the career site serves it.
_TBE_REQUISITION = re.compile(r"/([a-z]+\d+)/ats/careers/(?:requisition\.jsp|v2/viewRequisition)")
_TBE = "{urn:TBERss}"
_TBE_NAMESPACE = b'xmlns:taleo="urn:TBERss"'


def read_taleo_business(url: str, company: str) -> list[JobPosting]:
    """GET https://{data center}.tbe.taleo.net/{instance}/ats/servlet/Rss?org={org}&cws={site}

    The career site's RSS feed: one document of every posting the site
    lists, each with its whole text, unpaged and with no count. The site's
    own search pages ten rows at a time through a next link bound to the
    session and states no count either; walked to its end, it listed the
    feed's requisitions one for one on nine tenants, 12 to 326 postings
    (2026-12-13). An org or site that does not exist redirects to an HTML
    error page, which fails the pull, and a row with no title or link makes
    it partial. Rows name no employer (the feed's
    title is the tenant's legal name in capitals). An item's `pubDate` is
    later than the posting page's `datePosted` (Alexandria's requisition
    1394: 19 November against 5 October), so it is not the posting's date
    and none is read.
    """
    parsed = urlparse(url)
    instance = TBE_FEED.fullmatch(parsed.path)
    query = parse_qs(parsed.query)
    org, cws = (query.get(key, [""])[0] for key in ("org", "cws"))
    if instance is None or not org or not cws.isdigit():
        raise ValueError(f"{url} names no Taleo Business Edition career site")
    resp = paced_get(url, headers={"Accept": "application/rss+xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    # The feed declares TBE's namespace on its root; anything else (the
    # error page a moved tenant redirects to) is not this board.
    if root.tag != "rss" or _TBE_NAMESPACE not in _root_start_tag(resp.content):
        raise ValueError(f"not a Taleo Business Edition feed: {resp.content[:200]!r}")
    seen: dict[str, JobPosting] = {}
    unread = False
    for item in root.iterfind("./channel/item"):
        title = item.findtext("title")
        place = _tbe_place(item)
        posting = posting_from_listing(
            company,
            title,
            [place],
            _tbe_posting_url(item.findtext("link") or ""),
            0,
            raw={
                "reqId": item.findtext(f"{_TBE}reqId"),
                "pubDate": item.findtext("pubDate"),
                "location": item.findtext(f"{_TBE}location"),
                "department": item.findtext(f"{_TBE}department"),
            },
            description=join_posting_sections(
                title, place, clean_html(item.findtext(f"{_TBE}html-description") or "")
            ),
        )
        if posting is None:
            unread = True
        else:
            seen.setdefault(posting.url, posting)
    postings = list(seen.values())
    # A row with no title or no requisition link is a posting the pull did
    # not read, and on an authoritative board its absence would retire it.
    if unread:
        raise PartialPull(postings)
    return postings


def _tbe_posting_url(link: str) -> str | None:
    """The posting's career site page, from the older `requisition.jsp`
    address the feed links: `.../ats/careers/v2/viewRequisition?org=&cws=&rid=`,
    the spelling the aggregators and the catalog use. It is built from the
    link, not the listings URL, because a feed asked on another instance
    redirects to the tenant's own, whose links name it (Alexandria's feed
    asked on phf02 answered phe03's, 2026-12-13)."""
    parsed = urlparse(link)
    host = parsed.netloc.lower()
    instance = _TBE_REQUISITION.fullmatch(parsed.path)
    query = parse_qs(parsed.query)
    org, cws, rid = (query.get(key, [""])[0] for key in ("org", "cws", "rid"))
    if not host.endswith(TBE_DOMAIN) or instance is None or not org or not cws or not rid:
        return None
    params = urlencode({"org": org, "cws": cws, "rid": rid})
    return f"https://{host}/{instance.group(1)}/ats/careers/v2/viewRequisition?{params}"


def _root_start_tag(raw: bytes) -> bytes:
    """The feed's root start tag, where its namespaces are declared."""
    start = raw.find(b"<rss")
    return raw[start : raw.find(b">", start) + 1] if start >= 0 else b""


def _tbe_place(item: ET.Element) -> str:
    """The posting's city, state and country. The feed's `location` is the
    tenant's own name for the place ("Newnham Campus", "1148 - Recology Eel
    River - Fortuna"), read only where no city is given (one of NVR's 69,
    2026-12-13)."""
    city, region, country = (
        (item.findtext(f"{_TBE}{tag}") or "").strip()
        for tag in ("locationCity", "locationState", "locationCountry")
    )
    if not city:
        return (item.findtext(f"{_TBE}location") or "").strip()
    return location_label({"city": city, "region": region, "country": country})


def taleo_business_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the career site a TBE search page, posting or older .jsp
    page is on: its `org` and `cws` are in the query."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    instance = _TBE_CAREERS.match(parsed.path)
    query = parse_qs(parsed.query)
    org, cws = (query.get(key, [""])[0] for key in ("org", "cws"))
    if not host.endswith(TBE_DOMAIN) or instance is None or not org or not cws.isdigit():
        return ()
    feed = (
        f"https://{host}/{instance.group(1)}/ats/servlet/Rss?{urlencode({'org': org, 'cws': cws})}"
    )
    return (Board(feed, org),)
