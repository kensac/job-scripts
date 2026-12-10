"""Fetch listings from the JazzHR board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    location_label,
    paced_get,
    parse_board_xml,
    posting_from_listing,
    tenant_label,
    url_segments,
)
from core.fetching.posting import JobPosting


def read_jazzhr(url: str, company: str) -> list[JobPosting]:
    """GET https://app.jazz.co/feeds/export/jobs/{subdomain}

    The export feed JazzHR publishes for job boards: one XML document of every
    open posting with its whole text, no paging and no date. Its urls matched
    the links on {subdomain}.applytojob.com/apply one for one on Space
    Dynamics Laboratory (23) on 2026-11-01. A subdomain that does not exist
    answers 404.
    """
    resp = paced_get(url, headers={"Accept": "text/xml"})
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    if root.tag != "jobs":
        raise ValueError(f"not a JazzHR feed: {resp.content[:200]!r}")
    out: list[JobPosting] = []
    for job in root.iterfind("job"):
        raw = {e.tag: e.text for e in job if e.tag not in ("description", "buttons")}
        place = location_label(
            {"city": raw.get("city"), "region": raw.get("state"), "country": raw.get("country")}
        )
        p = posting_from_listing(
            company,
            raw.get("title"),
            [place],
            raw.get("url"),
            0,
            raw=raw,
            description=join_posting_sections(
                raw.get("title"), place, clean_html(job.findtext("description") or "")
            ),
        )
        if p:
            out.append(p)
    return out


JAZZHR_HOST = "app.jazz.co"
JAZZHR_FEED = "/feeds/export/jobs/"
# The paths on app.jazz.co that end in a company's subdomain: the feed, and
# the careers widget an employer's page embeds.
_JAZZHR_PATHS = (JAZZHR_FEED, "/widgets/basic/create/")
# Each company's careers site, {subdomain}.applytojob.com.
_JAZZHR_SITES = "applytojob.com"


def jazzhr_board_of(url: str) -> tuple[Board, ...]:
    """The board a JazzHR careers site, posting or widget names."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    subdomain = tenant_label(host, _JAZZHR_SITES, PLATFORM_LABELS)
    if host == JAZZHR_HOST:
        for prefix in _JAZZHR_PATHS:
            if parsed.path.startswith(prefix):
                subdomain = next(iter(url_segments(parsed.path.removeprefix(prefix))), None)
    if not subdomain:
        return ()
    return (Board(f"https://{JAZZHR_HOST}{JAZZHR_FEED}{subdomain}", subdomain),)
