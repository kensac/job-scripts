"""Fetch listings from the ClearCompany board format (HRMDirect included)."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    query_value,
)
from core.fetching.posting import JobPosting

# The career site script's own API: one site's postings at /v1/<site id>,
# its settings at /v1/settings/<site id> and so on.
CLEARCOMPANY_API = "careers-api.clearcompany.com"
_GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
CLEARCOMPANY_LIST = re.compile(rf"/v1/({_GUID})")
# Every path on the API that names a site: the list, a posting, settings,
# styling, logging and the chatbot.
_CLEARCOMPANY_API_SITE = re.compile(rf"/v1/(?:[a-z-]+/)?({_GUID})(?:/|$)")
# The career site script, which an employer's page loads with the site id as
# `?siteId=` or as the tag's `data-site-id` (apply.clearcompany.com, where
# every HRMDirect tenant host redirects: musco, lieflabs, htg, 2026-11-28).
_CLEARCOMPANY_SCRIPT_HOST = "careers-content.clearcompany.com"
_CLEARCOMPANY_DATA_SITE = re.compile(rf"""data-site-id\s*=\s*["']({_GUID})["']""")
# The API answers any page size asked whole: 7, 10 and 1,000 on 2026-11-28.
# The largest of them reads every board seen that day in one request.
_CLEARCOMPANY_PAGE = 1000


def _board(site: str) -> Board:
    site = site.lower()
    return Board(f"https://{CLEARCOMPANY_API}/v1/{site}", site)


def clearcompany_board_of(url: str) -> tuple[Board, ...]:
    """The site an API call or the career site script's URL names."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == CLEARCOMPANY_API:
        site = _CLEARCOMPANY_API_SITE.match(parsed.path)
        return (_board(site.group(1)),) if site else ()
    if host == _CLEARCOMPANY_SCRIPT_HOST:
        site = query_value(parsed.query, "siteId")
        return (_board(site),) if re.fullmatch(_GUID, site) else ()
    return ()


def clearcompany_board_on_page(url: str, html: str) -> tuple[Board, ...]:
    """The sites a page hands the career site script in `data-site-id`."""
    if _CLEARCOMPANY_SCRIPT_HOST not in html:
        return ()
    return tuple(_board(site) for site in dict.fromkeys(_CLEARCOMPANY_DATA_SITE.findall(html)))


def _clearcompany_posted(text: str | None) -> int:
    if not text:
        return 0
    try:
        day = datetime.datetime.fromisoformat(text)
    except ValueError:
        return 0
    return int(day.replace(tzinfo=day.tzinfo or datetime.UTC).timestamp())


def _clearcompany_places(job: dict) -> list[str]:
    """Each place a posting names. One with no city (a nationwide remote
    posting) is spelled only in the summary line ("Remote (US)")."""
    places = []
    for loc in job.get("locations") or []:
        if not loc.get("city"):
            return [job.get("location") or ""]
        places.append(
            ", ".join(str(loc[k]) for k in ("city", "subdivision", "country") if loc.get(k))
        )
    return places or [job.get("location") or ""]


def read_clearcompany(url: str, company: str) -> list[JobPosting]:
    """GET https://careers-api.clearcompany.com/v1/{site id}?pageIndex={n}&pageSize={size}

    The call the career site script makes: a page of postings, each with
    its whole text, and `totalCount` on every page. A site id no site has
    answers 404. Musco listed 22 of 22 on 2026-11-28. Rows name no
    employer, and `postedDate` only where the site shows it. A posting is
    kept at its page on the tenant's portal, the apply link without
    `/apply`. A page shorter than asked before the count is reached, a
    posting seen twice, or fewer postings than the largest count any page
    stated leaves the pull partial.
    """
    site = CLEARCOMPANY_LIST.fullmatch(urlparse(url).path)
    if site is None:
        raise ValueError(f"not a ClearCompany site: {url}")
    endpoint = f"https://{CLEARCOMPANY_API}/v1/{site.group(1)}"
    jobs: dict[str, dict] = {}
    complete = True
    index = total = 0
    while True:
        resp = paced_get(
            endpoint, params={"pageIndex": str(index), "pageSize": str(_CLEARCOMPANY_PAGE)}
        )
        resp.raise_for_status()
        body = resp.json()
        page = body["results"]
        total = max(total, int(body["totalCount"]))
        for job in page:
            if job["id"] in jobs:
                complete = False
            jobs[job["id"]] = job
        index += 1
        if index * _CLEARCOMPANY_PAGE >= total:
            break
        if len(page) < _CLEARCOMPANY_PAGE:
            complete = False
            break
    out: list[JobPosting] = []
    for job in jobs.values():
        title = job.get("positionTitle")
        places = _clearcompany_places(job)
        apply = job.get("applyLink") or ""
        page_url = apply.split("?", 1)[0].removesuffix("/apply") if "/apply" in apply else None
        p = posting_from_listing(
            company,
            title,
            places,
            page_url,
            _clearcompany_posted(job.get("postedDate")),
            raw=job,
            description=join_posting_sections(
                title, "; ".join(places), clean_html(job.get("description") or "")
            ),
        )
        if p:
            out.append(p)
    if not complete or len(jobs) < total:
        raise PartialPull(out)
    return out
