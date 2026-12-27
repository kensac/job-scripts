"""Fetch listings from the Oracle board format."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse, urlunparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

# Oracle Recruiting's candidate-experience API honoured limit=200 on Nokia's
# site (617 postings) on 2026-09-05.
_ORACLE_PAGE = 200


def read_oracle(url: str, company: str) -> list[JobPosting]:
    """GET https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?siteNumber=CX_1

    The site number on the listings URL is the one in the tenant's own posting
    URLs (/hcmUI/CandidateExperience/en/sites/{site}/job/{id}). The finder
    goes on the URL verbatim because Oracle reads its ; and , unencoded. A row
    carries a short description and, when the tenant filled them in, its
    qualifications and responsibilities; the full text is one more call per
    row, which the resolver makes.
    """
    parsed = urlparse(url)
    site = (parse_qs(parsed.query).get("siteNumber") or ["CX_1"])[0]
    endpoint = urlunparse(parsed._replace(query="", fragment=""))
    base = f"https://{parsed.netloc}/hcmUI/CandidateExperience/en/sites/{site}/job/"
    seen: dict[str, JobPosting] = {}
    offset = 0
    total: int | None = None
    while True:
        finder = (
            f"findReqs;siteNumber={site},limit={_ORACLE_PAGE},offset={offset},"
            "sortBy=POSTING_DATES_DESC"
        )
        resp = paced_get(
            f"{endpoint}?onlyData=true&expand=requisitionList.secondaryLocations&finder={finder}",
        )
        resp.raise_for_status()
        items = resp.json().get("items") or [{}]
        page = items[0].get("requisitionList") or []
        for j in page:
            p = posting_from_listing(
                company,
                j.get("Title"),
                [
                    j.get("PrimaryLocation"),
                    *[s.get("Name") for s in j.get("secondaryLocations") or []],
                ],
                base + str(j["Id"]) if j.get("Id") else None,
                iso_posted_timestamp(f"{j['PostedDate']}T00:00:00+00:00")
                if j.get("PostedDate")
                else 0,
                raw=j,
            )
            if p:
                seen[p.url] = p
        if total is None:
            total = int(items[0].get("TotalJobsCount") or 0)
        offset += len(page)
        if not page or offset >= total:
            # Oracle serves at most 10,000 rows of a search: past that the
            # page is empty and the count reads 0 (AutoZone listed 10,788,
            # Marriott 12,979, on 2026-10-05). The newest 10,000 arrive, by
            # the sort above, and the rest are unseen, not closed. Nor is the
            # row a requisition posted mid-pull pushes past the count: the
            # walk reads another row twice in its place, so the count is of
            # distinct postings, not rows.
            postings = list(seen.values())
            if len(postings) < total:
                raise PartialPull(postings)
            return postings


ORACLE_DOMAIN = "oraclecloud.com"
# The requisitions search every site of a tenant is read through.
_ORACLE_SEARCH = "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
# A Fusion Applications tenant: eicl.fa.em5.oraclecloud.com.
_ORACLE_TENANT = re.compile(r"([a-z0-9-]+)\.fa\.(?:[a-z0-9-]+\.)*oraclecloud\.com")
# Any page of a candidate experience site: its search, a posting, its root.
_ORACLE_SITE_PAGE = re.compile(r"/hcmUI/CandidateExperience/[A-Za-z_-]+/sites/([^/]+)")
# A site number as Oracle assigns it: CX, CX_1, CX_1001 (every site of the
# three tenants read on 2026-12-14). A site's URL may carry a name the
# tenant chose instead (Carnival's CORP, whose site number is CX_4001); the
# search answers to it too, but only the number is the site's identity, so
# a named site is read off its page.
_ORACLE_SITE_NUMBER = re.compile(r"CX(?:_\d+)?")
# The site number every candidate experience page declares on its <base>.
_ORACLE_PAGE_SITE = re.compile(r"""data-sitenumber=["'](CX(?:_\d+)?)["']""")
# The candidate experience root, which redirects to the tenant's default
# site: CX_1 at American Express, CX_2001 at Fortinet and Carnival's CORP
# (CX_4001), each the active site its site list orders first, with sequence
# number 0 (recruitingCESites, 2026-12-14).
_ORACLE_ROOT = "/hcmUI/CandidateExperience/"


def _oracle_board(host: str, site: str) -> Board:
    tenant = _ORACLE_TENANT.fullmatch(host)
    label = tenant.group(1) if tenant else host.split(".")[0]
    return Board(f"https://{host}{_ORACLE_SEARCH}?siteNumber={site}", f"{label}/{site}")


def oracle_board_of(url: str) -> tuple[Board, ...]:
    """The requisitions search of the site a candidate experience page, a
    posting or the search itself names by its site number."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if not host.endswith(f".{ORACLE_DOMAIN}"):
        return ()
    if parsed.path == _ORACLE_SEARCH:
        site = (parse_qs(parsed.query).get("siteNumber") or [""])[0]
    else:
        page = _ORACLE_SITE_PAGE.match(parsed.path)
        site = page.group(1) if page else ""
    return (_oracle_board(host, site),) if _ORACLE_SITE_NUMBER.fullmatch(site) else ()


def oracle_board_on_page(url: str, text: str) -> tuple[Board, ...]:
    """The site a candidate experience page declares, for a URL that names
    the site by the tenant's own name for it."""
    host = urlparse(url).netloc.lower()
    if not _ORACLE_TENANT.fullmatch(host):
        return ()
    found = _ORACLE_PAGE_SITE.search(text)
    return (_oracle_board(host, found.group(1)),) if found else ()


def oracle_board_page(url: str) -> str | None:
    """The candidate experience root of a tenant whose URL names no site:
    its bare host, which lands on the Fusion sign-in page. Oracle redirects
    the root to the tenant's default site. A URL that names a site, by
    number or by name, is read as it is."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if not _ORACLE_TENANT.fullmatch(host) or _ORACLE_SITE_PAGE.match(parsed.path):
        return None
    if parsed.path.startswith("/hcmRestApi/"):
        return None
    return f"https://{host}{_ORACLE_ROOT}"
