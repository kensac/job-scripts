"""Fetch listings from the Personio board format.

Every Personio careers site (`<tenant>.jobs.personio.com`, or the older
`.de`) serves one XML document of every published position at its own
`/xml`, each with its whole text, offices and creation time.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    iter_board_xml,
    paced_get,
    posting_from_listing,
    raise_for_board,
)
from core.fetching.posting import JobPosting

# A careers site's host: the tenant's label under jobs.personio.com or
# jobs.personio.de. Both serve every tenant, and each spells the posting
# links with the host it was asked on (2026-12-14).
PERSONIO_HOST = re.compile(r"([a-z0-9][a-z0-9-]*)\.jobs\.personio\.(?:com|de)")
PERSONIO_FEED = "/xml"
# The feed's root and item elements.
_ROOT = "workzag-jobs"
_POSITION = "position"
# A position's fields that are its title, places, link or text, read into the
# posting itself rather than kept in raw. `jobDescriptionCombined`, on some
# tenants only, is the same text again as one HTML block.
_NOT_RAW = frozenset(
    {
        "name",
        "office",
        "additionalOffices",
        "applyUrl",
        "jobDescriptions",
        "jobDescriptionCombined",
    }
)


def read_personio(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.jobs.personio.com/xml

    One unpaged XML document of every published position, with no count. It
    held the careers page's positions one for one on Aily Labs (6), planqc
    (18), Personio (63), LiveEO (20) and Ohpen (15) on 2026-12-14. A board
    with no openings is an empty root; a tenant that does not exist answers
    404. A position names a legal entity (`subcompany`) where it names one at
    all, so the source names the company.
    """
    resp = paced_get(url, headers={"Accept": "application/xml"})
    raise_for_board(resp)
    out: list[JobPosting] = []
    for position in iter_board_xml(resp.content, _ROOT, _POSITION):
        posting = _personio_posting(position, url, company)
        if posting:
            out.append(posting)
    return out


def _personio_posting(position: ET.Element, url: str, company: str) -> JobPosting | None:
    title = position.findtext("name")
    places = [
        position.findtext("office"),
        *(office.text for office in position.iterfind("additionalOffices/office")),
    ]
    sections = [
        join_posting_sections(section.findtext("name"), clean_html(section.findtext("value") or ""))
        for section in position.iterfind("jobDescriptions/jobDescription")
    ]
    place = "; ".join(p.strip() for p in places if p and p.strip())
    return posting_from_listing(
        company,
        title,
        places,
        position.findtext("applyUrl") or _posting_url(url, position.findtext("id")),
        iso_posted_timestamp(position.findtext("createdAt")),
        raw={child.tag: _raw_value(child) for child in position if child.tag not in _NOT_RAW},
        # A tenant can publish its positions with no sections (planqc, LiveEO
        # and Personio itself, 2026-12-14). Such a posting carries no text,
        # so the page tiers read its page, which is server rendered.
        description=join_posting_sections(title, place, *sections) if any(sections) else "",
    )


def _raw_value(element: ET.Element) -> str | dict[str, str]:
    """An element's text, or for one with children (`salaryInformation`)
    each child's text by its name."""
    children = list(element)
    if children:
        return {child.tag: (child.text or "").strip() for child in children}
    return (element.text or "").strip()


def _posting_url(url: str, position_id: str | None) -> str | None:
    """The position's page on the host the feed was asked on, for a position
    without an `applyUrl`."""
    if not position_id:
        return None
    return f"https://{urlparse(url).netloc.lower()}/job/{position_id.strip()}"


def personio_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the Personio careers site a page is on: the site, a
    position, its apply form or the feed itself. The host keeps the domain
    it was written with, because the feed spells its posting links with it."""
    host = urlparse(url).netloc.lower()
    found = PERSONIO_HOST.fullmatch(host)
    if not found:
        return ()
    return (Board(f"https://{host}{PERSONIO_FEED}", found.group(1)),)
