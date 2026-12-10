"""Fetch listings from the Freshteam board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    iso_posted_timestamp,
    location_label,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

FRESHTEAM_DOMAIN = "freshteam.com"
# The feed the careers widget reads, on the tenant host.
FRESHTEAM_FEED = "/hire/widgets/jobs.json"
# Freshteam's own labels beside the common ones: its asset host.
_FRESHTEAM_OWN = PLATFORM_LABELS | {"assets"}


def freshteam_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the Freshteam tenant host a page is served from: its
    careers portal, a posting, or the feed itself."""
    host = urlparse(url).netloc.lower()
    tenant = tenant_label(host, FRESHTEAM_DOMAIN, _FRESHTEAM_OWN)
    if tenant is None:
        return ()
    return (Board(f"https://{host}{FRESHTEAM_FEED}", tenant),)


def read_freshteam(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.freshteam.com/hire/widgets/jobs.json

    The careers widget's feed: every posting the portal lists in one unpaged
    reply with no count, each with its text, and the tenant's offices
    (`branches`) the postings name by `branch_id`. It held the portal's
    postings one for one on Engagedly (1) on 2026-11-28. A host no tenant
    has answers 200 with an HTML "We couldn't find" page, which is no JSON
    and fails the pull, so an empty list is an empty board. Rows name no
    employer, and link the posting on the employer's own site; the tenant
    host serves it at /jobs/<unique id>.
    """
    resp = paced_get(url, headers={"Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError(f"not a Freshteam feed: {str(data)[:200]}")
    branches = {
        b.get("id"): location_label(
            {"city": b.get("city"), "region": b.get("state"), "country": b.get("country_code")}
        )
        for b in data.get("branches") or []
    }
    host = urlparse(url).netloc
    out: list[JobPosting] = []
    for j in data["jobs"]:
        if j.get("deleted") or not j.get("unique_id"):
            continue
        title = j.get("title")
        places = [branches.get(j.get("branch_id")) or "", *(["Remote"] if j.get("remote") else [])]
        p = posting_from_listing(
            company,
            title,
            places,
            f"https://{host}/jobs/{j['unique_id']}",
            iso_posted_timestamp(j.get("created_at")),
            raw=j,
            description=join_posting_sections(
                title, "; ".join(x for x in places if x), clean_html(j.get("description") or "")
            ),
        )
        if p:
            out.append(p)
    return out
