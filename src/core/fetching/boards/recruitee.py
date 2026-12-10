"""Fetch listings from the Recruitee board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

# Bulk that repeats the text or belongs to the application form.
_RECRUITEE_DROP = frozenset({"requirements", "translations", "open_questions"})


def read_recruitee(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.recruitee.com/api/offers/

    One JSON reply of every published offer with its whole text (a
    description and requirements), unpaged and with no count. It held the
    careers page's 62 offers on Hard Rock Digital on 2026-11-01. A tenant
    that does not exist, or has left Recruitee, answers 404.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    out: list[JobPosting] = []
    for j in resp.json()["offers"]:
        places = [loc.get("name") for loc in j.get("locations") or []] or [j.get("location")]
        p = posting_from_listing(
            company,
            j.get("title"),
            places,
            j.get("careers_url"),
            iso_posted_timestamp((j.get("published_at") or "").replace(" UTC", "+00:00")),
            raw={k: v for k, v in j.items() if k not in _RECRUITEE_DROP},
            description=join_posting_sections(
                j.get("title"),
                "; ".join(x for x in places if x),
                clean_html(j.get("description") or ""),
                clean_html(j.get("requirements") or ""),
            ),
        )
        if p:
            out.append(p)
    return out


RECRUITEE_DOMAIN = "recruitee.com"
RECRUITEE_OFFERS = "/api/offers"


def recruitee_board_of(url: str) -> tuple[Board, ...]:
    """The offers of the Recruitee tenant host a page is served from."""
    tenant = tenant_label(urlparse(url).netloc, RECRUITEE_DOMAIN, PLATFORM_LABELS)
    if not tenant:
        return ()
    return (Board(f"https://{tenant}.{RECRUITEE_DOMAIN}{RECRUITEE_OFFERS}/", tenant),)
