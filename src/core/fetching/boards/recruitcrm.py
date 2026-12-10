"""Fetch listings from the Recruit CRM board format."""

from __future__ import annotations

from urllib.parse import quote, unquote, urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_post,
    posting_from_listing,
    query_value,
    url_segments,
)
from core.fetching.posting import JobPosting

# A tenant's jobs page is recruitcrm.io/jobs/<page name>, and each posting
# recruitcrm.io/apply/<job slug>, which names no page.
RECRUITCRM_HOST = "recruitcrm.io"
RECRUITCRM_SITE = "jobs"
_RECRUITCRM_APPLY = f"https://{RECRUITCRM_HOST}/apply/"
# The call the jobs page's script makes, keyed by the page name in `account`.
_RECRUITCRM_API = "albatross.recruitcrm.io"
_RECRUITCRM_LIST = "/v1/external-pages/jobs-by-account/get"
# The call answers only a request from the jobs page's origin: without the
# header it says "You are not allowed to access this URL" (2026-11-28).
_RECRUITCRM_ORIGIN = {"Origin": f"https://{RECRUITCRM_HOST}"}
# The page asks for 10 rows at a time and stops at an empty page. A limit of
# 500 answered all 54 of NOW CFO's postings in one reply in the same order
# as the 10-row pages (2026-11-28), so a larger page reads most boards in
# two calls; the walk still stops only at an empty page, as the page's does,
# so a server cap below the limit cannot end it early.
_RECRUITCRM_PAGE = 100


def recruitcrm_board_of(url: str) -> tuple[Board, ...]:
    """The jobs page a Recruit CRM page names: /jobs/<page> on the site,
    or the listing call's `account`."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == _RECRUITCRM_API and parsed.path == _RECRUITCRM_LIST:
        page = query_value(parsed.query, "account")
    elif host in (RECRUITCRM_HOST, f"www.{RECRUITCRM_HOST}"):
        segments = url_segments(parsed.path)
        page = unquote(segments[1]) if len(segments) == 2 and segments[0] == RECRUITCRM_SITE else ""
    else:
        return ()
    if not page:
        return ()
    return (Board(f"https://{RECRUITCRM_HOST}/{RECRUITCRM_SITE}/{quote(page)}", page),)


def read_recruitcrm(url: str, company: str) -> list[JobPosting]:
    """POST https://albatross.recruitcrm.io/v1/external-pages/jobs-by-account/get?account={page}&batch=true

    The call the jobs page makes, `limit`/`offset` in the body; it states no
    count, so a pull is complete when it reads to an empty page with no row
    seen twice. Each row carries its text. An unknown page answers status
    "fail" ("Unauthorized"), which fails the pull, so an empty list is an
    empty board. A row's `companyname` is the client a staffing tenant hires
    for, shown only when `showcompany` is set, and empty on every row of the
    two tenants read (2026-11-28), so the source names the company.
    """
    page = unquote(url_segments(urlparse(url).path)[1])
    rows: dict[str, dict] = {}
    offset = 0
    while True:
        resp = paced_post(
            f"https://{_RECRUITCRM_API}{_RECRUITCRM_LIST}",
            params={"account": page, "batch": "true"},
            json={"limit": _RECRUITCRM_PAGE, "offset": offset, "search_data": "", "onlyJobs": True},
            headers=_RECRUITCRM_ORIGIN,
        )
        resp.raise_for_status()
        data = resp.json()
        jobs = (data.get("data") or {}).get("jobs") if data.get("status") == "success" else None
        if not isinstance(jobs, list):
            raise ValueError(f"not a Recruit CRM listing: {str(data)[:200]}")
        if not jobs:
            break
        if any(j.get("slug") in rows for j in jobs):
            # A page repeating one already read: the order moved mid-pull.
            raise PartialPull(_postings(rows.values(), company))
        rows.update((j.get("slug"), j) for j in jobs)
        offset += len(jobs)
    return _postings(rows.values(), company)


def _postings(rows, company: str) -> list[JobPosting]:
    out: list[JobPosting] = []
    for j in rows:
        if not j.get("slug"):
            continue
        title = j.get("name")
        places = [j.get("city") or ""]
        p = posting_from_listing(
            company,
            title,
            places,
            f"{_RECRUITCRM_APPLY}{j['slug']}",
            0,
            raw={k: v for k, v in j.items() if k not in ("jdtext", "job_application_settings")},
            description=join_posting_sections(
                title,
                j.get("city") or "",
                j.get("description") or "",
                clean_html(j.get("jdtext") or ""),
            ),
        )
        if p:
            out.append(p)
    return out
