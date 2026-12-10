"""Fetch listings from the PageUp board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    parse_board_xml,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

# The external careers site's feed. /ci/ is the internal site's.
PAGEUP_FEED = re.compile(r"/\d+/cw/[a-z-]+/rss/?")
PAGEUP_HOST = "careers.pageuppeople.com"
# Any page of an external careers site: /{instance}/cw/{language}/...
_PAGEUP_SITE = re.compile(r"/(\d+)/cw/([a-z-]+)(?:/.*)?")
_JOB = "{http://pageuppeople.com/}"
_ATOM = "{http://www.w3.org/2005/Atom}"


def read_pageup(url: str, company: str) -> list[JobPosting]:
    """GET https://careers.pageuppeople.com/{instance}/cw/{language}/rss

    One RSS document of every posting on the external careers site, each
    with its whole text (`job:description`; the plain `description` is a
    snippet), unpaged and with no count. Mutual of Omaha's held 68 on
    2026-11-01, the 20 the listing page showed plus the 48 it said were more.
    """
    resp = paced_get(url, headers={"Accept": "application/rss+xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    if root.tag != "rss":
        raise ValueError(f"not an RSS feed: {resp.content[:200]!r}")
    out: list[JobPosting] = []
    for item in root.iterfind("./channel/item"):
        title = item.findtext("title")
        place = item.findtext(f"{_JOB}location")
        raw = {
            e.tag.rsplit("}", 1)[-1]: e.text
            for e in item
            if e.tag not in ("description", f"{_JOB}description")
        }
        p = posting_from_listing(
            company,
            title,
            [place],
            item.findtext("link"),
            iso_posted_timestamp(item.findtext(f"{_ATOM}updated")),
            raw=raw,
            description=join_posting_sections(
                title, place, clean_html(item.findtext(f"{_JOB}description") or "")
            ),
        )
        if p:
            out.append(p)
    return out


def pageup_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the external careers site a PageUp page belongs to."""
    parsed = urlparse(url)
    site = _PAGEUP_SITE.fullmatch(parsed.path)
    if parsed.netloc.lower() != PAGEUP_HOST or not site:
        return ()
    instance, language = site.groups()
    return (Board(f"https://{PAGEUP_HOST}/{instance}/cw/{language}/rss", instance),)
