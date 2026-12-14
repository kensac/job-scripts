"""Fetch listings from the Keka Hire board format.

A Keka careers site (`<tenant>.keka.com/careers/`) is a script shell that
loads its portal by an id only the page names, then asks
`/careers/api/embedjobs/default/active/<portal id>` for every active job.
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    BoardNotFound,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

KEKA_DOMAIN = "keka.com"
# The careers page, spelled one way so one board has one listings URL.
KEKA_CAREERS = "/careers/"
# Keka's own hosts beside the common ones: its help centre and its CDN.
_KEKA_OWN = PLATFORM_LABELS | {"help", "cdn", "developers"}
# The portal id the careers page loads its documents by:
# fetch('/ats/documents/<portal id>/careerportal/<page>.html').
_KEKA_PORTAL = re.compile(
    r"/ats/documents/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/careerportal/"
)
# Where an unknown tenant is sent (2026-12-14).
_KEKA_NO_TENANT = "TenantNotFound"
# Text read into the posting itself, not kept in raw: the description and
# its first characters again.
_KEKA_TEXT = frozenset({"description", "excerpt"})


def read_keka(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.keka.com/careers/, then
    GET https://{tenant}.keka.com/careers/api/embedjobs/default/active/{portal id}

    The jobs call is keyed by a portal id that only the careers page names,
    and it answers a portal id the tenant does not have with `[]`, exactly as
    it answers a board with no openings (2026-12-14). So the listings URL is
    the careers page, and each pull reads the id off it: a stale id can
    never read as an empty board. The call answers every active job in one
    unpaged reply with its whole text, places and publication time, and no
    count; it held the careers page's 113 job links on Scimplify one for one
    on 2026-12-14. A tenant Keka does not have redirects to its
    TenantNotFound page, which is `BoardNotFound`.
    """
    host = urlparse(url).netloc.lower()
    page = paced_get(url, headers={"Accept": "text/html"})
    page.raise_for_status()
    if _KEKA_NO_TENANT in urlparse(page.url).path:
        raise BoardNotFound(page, f"{url} redirected to {page.url}")
    portal = _KEKA_PORTAL.search(page.text)
    if not portal:
        raise ValueError(f"no Keka portal id on {url}")
    resp = paced_get(f"https://{host}/careers/api/embedjobs/default/active/{portal.group(1)}")
    resp.raise_for_status()
    out: list[JobPosting] = []
    for job in resp.json():
        posting = _keka_posting(job, host, company)
        if posting:
            out.append(posting)
    return out


def _keka_posting(job: dict, host: str, company: str) -> JobPosting | None:
    # Titles arrive HTML-escaped ("Director - Legal &amp; Compliance").
    title = html.unescape(job.get("title") or "")
    places = _keka_places(job)
    body = clean_html(job.get("description") or "")
    return posting_from_listing(
        company,
        title,
        places,
        f"https://{host}/careers/jobdetails/{job['id']}" if job.get("id") else None,
        iso_posted_timestamp(job.get("publishedOn")),
        raw={k: v for k, v in job.items() if k not in _KEKA_TEXT},
        description=join_posting_sections(title, "; ".join(places), body) if body else "",
    )


def _keka_places(job: dict) -> list[str]:
    """Each job location by the name the tenant gave it (`Remote Qatar`,
    `Bangalore`), with its country where the name does not say it."""
    places = []
    for loc in job.get("jobLocations") or []:
        name = (loc.get("name") or loc.get("city") or "").strip()
        country = (loc.get("countryName") or "").strip()
        if name:
            places.append(name if not country or country in name else f"{name}, {country}")
    return places


def keka_board_of(url: str) -> tuple[Board, ...]:
    """The careers page of the Keka tenant host a page is on: the careers
    page, a job, the portal's documents or its jobs call."""
    host = urlparse(url).netloc.lower()
    tenant = tenant_label(host, KEKA_DOMAIN, _KEKA_OWN)
    if not tenant or not urlparse(url).path.lower().startswith(("/careers", "/ats/documents")):
        return ()
    return (Board(f"https://{host}{KEKA_CAREERS}", tenant),)
