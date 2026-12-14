"""Fetch listings from the Homerun board format.

Every Homerun careers site (`<slug>.homerun.co`, or the employer's own
domain, such as careers.ghost.org) links one Atom feed of every published
vacancy at `feed.homerun.co/<slug>`, each with its whole text, place and
the day it was posted.
"""

from __future__ import annotations

import datetime
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    paced_get,
    parse_board_xml,
    posting_from_listing,
    raise_for_board,
    tenant_label,
)
from core.fetching.posting import JobPosting

HOMERUN_DOMAIN = "homerun.co"
HOMERUN_FEED_HOST = f"feed.{HOMERUN_DOMAIN}"
# The feed's path: the careers site's slug. The feed also links a copy of
# itself at /<slug>_atom_<hash>.xml, which is not the board's address.
HOMERUN_FEED = re.compile(r"/([a-z0-9][a-z0-9-]*)/?", re.IGNORECASE)
_ATOM = "{http://www.w3.org/2005/Atom}"
# Homerun's own hosts: its marketing site, app, assets, feeds and the host an
# unknown slug is sent to, none of them a tenant's careers site.
_HOMERUN_OWN = PLATFORM_LABELS | {"feed", "cdn", "static", "404", "help"}


def read_homerun(url: str, company: str) -> list[JobPosting]:
    """GET https://feed.homerun.co/{slug}

    One unpaged Atom document of every published vacancy, with no count. It
    held the careers page's vacancies one for one on Homerun (5), Gradium
    (7) and Bitonic (2) on 2026-12-14. A board with no openings is a feed
    with no entries; a slug Homerun does not have redirects to
    404.homerun.co, which answers 404.

    An entry's `summary` and `content` are a sentence Homerun writes for
    every vacancy ("We're looking for a ... at ..."); its `description` is
    the vacancy's own text. Its `updated` is the day the page's JobPosting
    data gives as `datePosted`.
    """
    resp = paced_get(url, headers={"Accept": "application/atom+xml"})
    raise_for_board(resp)
    root = parse_board_xml(resp.content)
    if root.tag != f"{_ATOM}feed":
        raise ValueError(f"not an Atom feed: {resp.content[:200]!r}")
    out: list[JobPosting] = []
    for entry in root.iterfind(f"{_ATOM}entry"):
        posting = _homerun_posting(entry, company)
        if posting:
            out.append(posting)
    return out


def _homerun_posting(entry: ET.Element, company: str) -> JobPosting | None:
    title = entry.findtext(f"{_ATOM}title")
    link = entry.find(f"{_ATOM}link[@rel='alternate']")
    places = [loc.findtext(f"{_ATOM}name") for loc in entry.iterfind(f"{_ATOM}location")]
    body = clean_html(entry.findtext(f"{_ATOM}description") or "")
    return posting_from_listing(
        company,
        title,
        places,
        link.get("href") if link is not None else None,
        _homerun_posted(entry.findtext(f"{_ATOM}updated")),
        raw={
            "id": entry.findtext(f"{_ATOM}id"),
            "author": entry.findtext(f"{_ATOM}author/{_ATOM}name"),
            "department": entry.findtext(f"{_ATOM}department/{_ATOM}name"),
            "type": entry.findtext(f"{_ATOM}type/{_ATOM}name"),
            "salary_indication": entry.findtext(f"{_ATOM}salary_indication"),
            "updated": entry.findtext(f"{_ATOM}updated"),
            "locations": places,
        },
        description=(
            join_posting_sections(title, "; ".join(p for p in places if p), body) if body else ""
        ),
    )


def _homerun_posted(value: str | None) -> int:
    """An entry's `updated` (`2026-07-16 12:37:26`) is written without a
    zone and read in UTC: the feed's own `updated` writes its newest entry's
    time with +00:00 (2026-12-14)."""
    if not value or not value.strip():
        return 0
    posted = datetime.datetime.fromisoformat(value.strip())
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=datetime.UTC)
    return int(posted.timestamp())


def homerun_board_of(url: str) -> tuple[Board, ...]:
    """The feed of a Homerun careers site: its `<slug>.homerun.co` pages (the
    site, a vacancy, its apply form) and the feed itself, whose path is the
    slug. A site on the employer's own domain links its feed."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == HOMERUN_FEED_HOST:
        found = HOMERUN_FEED.fullmatch(parsed.path)
        slug = found.group(1).lower() if found else None
    else:
        slug = tenant_label(host, HOMERUN_DOMAIN, _HOMERUN_OWN)
    if not slug:
        return ()
    return (Board(f"https://{HOMERUN_FEED_HOST}/{slug}", slug),)
