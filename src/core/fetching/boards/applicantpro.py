"""Fetch listings from the ApplicantPro (isolved Talent Acquisition) board format."""

from __future__ import annotations

import datetime
import json
import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

# isolved serves the one platform under two domains: Cipher Tech Solutions on
# applicantpro.com and Lab Alley on isolvedhire.com answered the same list
# shape on 2026-11-28.
APPLICANTPRO_DOMAINS = ("applicantpro.com", "isolvedhire.com")
# The careers site's own list call, keyed by the site's numeric domain id.
APPLICANTPRO_LIST = re.compile(r"/core/jobs/(\d+)/?")
# The domain id is not in any URL of the site; its careers page hands it to
# the list component as `domainId : 1978`, beside `subdomainName`.
_APPLICANTPRO_DOMAIN_ID = re.compile(r"domainId\s*:\s*(\d+)")
# Public postings only; the internal board is the same call with 1.
_APPLICANTPRO_PARAMS = {"getParams": json.dumps({"isInternal": 0})}


def _applicantpro_tenant(host: str) -> tuple[str, str] | None:
    for domain in APPLICANTPRO_DOMAINS:
        tenant = tenant_label(host, domain, PLATFORM_LABELS)
        if tenant:
            return tenant, domain
    return None


def applicantpro_board_of(url: str) -> tuple[Board, ...]:
    """The board an ApplicantPro list call names. A careers page names its
    domain id only in its HTML (`applicantpro_board_on_page`)."""
    parsed = urlparse(url)
    tenant = _applicantpro_tenant(parsed.netloc.lower())
    listing = APPLICANTPRO_LIST.fullmatch(parsed.path)
    if not tenant or not listing:
        return ()
    return (Board(f"https://{tenant[0]}.{tenant[1]}/core/jobs/{listing.group(1)}", tenant[0]),)


def applicantpro_board_on_page(url: str, html: str) -> tuple[Board, ...]:
    """The board a tenant's careers page hands its list component."""
    tenant = _applicantpro_tenant(urlparse(url).netloc.lower())
    found = _APPLICANTPRO_DOMAIN_ID.search(html)
    if not tenant or not found:
        return ()
    return (Board(f"https://{tenant[0]}.{tenant[1]}/core/jobs/{found.group(1)}", tenant[0]),)


def _applicantpro_posted(text: str | None) -> int:
    try:
        day = datetime.datetime.strptime(f"{text} +0000", "%b %d, %Y %z")
    except TypeError, ValueError:
        return 0
    return int(day.timestamp())


def read_applicantpro(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.applicantpro.com/core/jobs/{domain id}?getParams={"isInternal":0}

    The call the careers page's list component makes: every open posting in
    one reply with `jobCount`, unpaged, without text. Cipher Tech Solutions
    listed 24 of 24 on 2026-11-28. A domain id no site has answers
    `success` with no jobs, as an empty board does, so the id is only ever
    read off the tenant's own page. The posting page is server rendered and
    the static tier reads it.
    """
    resp = paced_get(url, params=_APPLICANTPRO_PARAMS)
    resp.raise_for_status()
    body = resp.json()
    if not body.get("success"):
        raise ValueError(f"ApplicantPro refused {url}: {body.get('message')}")
    data = body["data"]
    rows = data["jobs"]
    out: list[JobPosting] = []
    for j in rows:
        p = posting_from_listing(
            company,
            j.get("title"),
            [j.get("jobLocation"), "Remote" if j.get("workplaceType") == "Remote" else None],
            j.get("jobUrl"),
            _applicantpro_posted(j.get("startDateRef")),
            raw=j,
        )
        if p:
            out.append(p)
    if len(rows) < int(data["jobCount"]):
        raise PartialPull(out)
    return out
