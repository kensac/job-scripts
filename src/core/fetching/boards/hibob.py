"""Fetch listings from the HiBob board format.

A HiBob careers site (`<tenant>.careers.hibob.com`) is a script shell whose
page asks its own `/api/job-ad` for every published job ad, naming the
tenant in a `companyIdentifier` header, as the page's own request does.
"""

from __future__ import annotations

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

HIBOB_DOMAIN = "careers.hibob.com"
HIBOB_JOB_ADS = "/api/job-ad"
# The header the careers page names its tenant in; without it the call
# answers 401 (2026-12-14).
_HIBOB_TENANT_HEADER = "companyIdentifier"
# An ad's sections, in the order the posting page shows them, each under the
# heading the tenant gave it in `sectionLabels` where it gave one.
_HIBOB_SECTIONS = ("description", "responsibilities", "requirements", "benefits")
# Text read into the posting itself, not kept in raw.
_HIBOB_TEXT = frozenset({*_HIBOB_SECTIONS, "sectionLabels"})


def read_hibob(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.careers.hibob.com/api/job-ad

    One unpaged JSON reply of every published ad (`jobAdDetails`), each with
    its whole text, place and publication time, and no count. It held the
    careers page's "Total" one for one on CloudNC (7), Diraq (15), Zepz (35)
    and Digital Asset (33) on 2026-12-14. A tenant with no careers site
    answers 404, and a name HiBob has no tenant for answers 401; either is
    no board. An ad open in two places is two ads, each with its own id.
    """
    tenant = _hibob_tenant(url)
    resp = paced_get(url, headers={_HIBOB_TENANT_HEADER: tenant})
    if resp.status_code in (401, 404):
        raise BoardNotFound(resp, f"{url} answered {resp.status_code} for tenant {tenant}")
    resp.raise_for_status()
    host = urlparse(url).netloc.lower()
    out: list[JobPosting] = []
    for ad in resp.json()["jobAdDetails"]:
        posting = _hibob_posting(ad, host, company)
        if posting:
            out.append(posting)
    return out


def _hibob_tenant(url: str) -> str:
    tenant = tenant_label(urlparse(url).netloc, HIBOB_DOMAIN, PLATFORM_LABELS)
    if not tenant:
        raise ValueError(f"{url} names no HiBob tenant")
    return tenant


def _hibob_posting(ad: dict, host: str, company: str) -> JobPosting | None:
    title = ad.get("title")
    places = _hibob_places(ad)
    labels = ad.get("sectionLabels") or {}
    sections = [
        join_posting_sections(labels.get(key), clean_html(ad[key]))
        for key in _HIBOB_SECTIONS
        if ad.get(key)
    ]
    return posting_from_listing(
        company,
        title,
        places,
        f"https://{host}/jobs/{ad['id']}" if ad.get("id") else None,
        iso_posted_timestamp(ad.get("publishedAt")),
        raw={k: v for k, v in ad.items() if k not in _HIBOB_TEXT},
        description=(
            join_posting_sections(title, "; ".join(places), *sections) if sections else ""
        ),
    )


def _hibob_places(ad: dict) -> list[str]:
    """Where an ad is, as its page shows it: each posting location's display
    value (`Santa Monica - USA`), else the ad's site, each with its country
    where the label does not already name it. Diraq's ad for Santa Monica
    names Palo Alto as its site (2026-12-14), so the site is the fallback."""
    named = [
        (loc.get("displayValue") or loc.get("name"), loc.get("country"))
        for loc in ad.get("postingLocations") or []
    ] or [(ad.get("site"), ad.get("country"))]
    return [
        label if not country or country in label else f"{label}, {country}"
        for label, country in named
        if label
    ]


def hibob_board_of(url: str) -> tuple[Board, ...]:
    """The job ads of the HiBob careers site a page is on: the site, its job
    list, a job, or the call itself."""
    tenant = tenant_label(urlparse(url).netloc, HIBOB_DOMAIN, PLATFORM_LABELS)
    if not tenant:
        return ()
    return (Board(f"https://{tenant}.{HIBOB_DOMAIN}{HIBOB_JOB_ADS}", tenant),)
