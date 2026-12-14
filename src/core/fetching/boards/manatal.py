"""Fetch listings from the Manatal board format.

Manatal publishes each customer's career page through its open career-page
API, `core.api.manatal.com/open/v3/career-page/<slug>/jobs/`, the data its
career pages (`<slug>.careers-page.com`, `www.careers-page.com/<slug>`)
are built from: every published job with its whole text and place.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    raise_for_board,
    tenant_label,
    url_segments,
)
from core.fetching.posting import JobPosting

MANATAL_API_HOST = "core.api.manatal.com"
MANATAL_JOBS = re.compile(r"/open/v3/career-page/([a-z0-9][a-z0-9_-]*)/jobs/", re.IGNORECASE)
# The career page's own hosts: a tenant's label under careers-page.com, and
# the classic page at www.careers-page.com/<slug>, which serves each job at
# /<slug>/job/<hash> (2026-12-14).
_CAREERS_PAGE_DOMAIN = "careers-page.com"
_CLASSIC_HOST = f"www.{_CAREERS_PAGE_DOMAIN}"
# The API answers 100 jobs a page as readily as 10; it states `count` on
# every page and links the next one (2026-12-14).
_MANATAL_PAGE_SIZE = 100
# Text read into the posting itself, not kept in raw.
_MANATAL_TEXT = frozenset({"description"})


def read_manatal(url: str, company: str) -> list[JobPosting]:
    """GET https://core.api.manatal.com/open/v3/career-page/{slug}/jobs/

    Pages of jobs, each with its text and place but no date, stating the
    board's `count` and linking the `next` page until the last. A pull that
    holds fewer distinct jobs than the first page's count is partial. It held
    Syfe's 44 on 2026-12-14, as many as Syfe's career page listed over its
    three pages. A slug Manatal does not have answers 404.
    """
    found = MANATAL_JOBS.fullmatch(urlparse(url).path)
    if not found:
        raise ValueError(f"not a Manatal career-page jobs URL: {url}")
    slug = found.group(1)
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    page: str | None = url
    params: dict[str, int] | None = {"page_size": _MANATAL_PAGE_SIZE}
    while page:
        resp = paced_get(page, params=params)
        raise_for_board(resp)
        data = resp.json()
        if stated is None:
            stated = int(data["count"])
        for job in data["results"]:
            posting = _manatal_posting(job, slug, company)
            if posting:
                seen[posting.url] = posting
        # `next` carries the page and its size in its own query.
        page, params = data.get("next"), None
    postings = list(seen.values())
    if len(postings) < (stated or 0):
        raise PartialPull(postings)
    return postings


def _manatal_posting(job: dict, slug: str, company: str) -> JobPosting | None:
    title = job.get("position_name")
    place = (job.get("location_display") or "").strip()
    places = [place, *(["Remote"] if job.get("is_remote") else [])]
    body = clean_html(job.get("description") or "")
    return posting_from_listing(
        company,
        title,
        places,
        f"https://{_CLASSIC_HOST}/{slug}/job/{job['hash']}" if job.get("hash") else None,
        0,
        raw={k: v for k, v in job.items() if k not in _MANATAL_TEXT},
        description=(
            join_posting_sections(title, "; ".join(p for p in places if p), body) if body else ""
        ),
    )


def manatal_board_of(url: str) -> tuple[Board, ...]:
    """The jobs call of the Manatal career page a URL is on: a tenant's
    `<slug>.careers-page.com` page, the classic `www.careers-page.com/<slug>`
    page or one of its jobs, or the call itself."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == MANATAL_API_HOST:
        found = MANATAL_JOBS.match(parsed.path)
        slug = found.group(1) if found else None
    elif host in (_CLASSIC_HOST, _CAREERS_PAGE_DOMAIN):
        segments = url_segments(parsed.path)
        slug = segments[0] if segments else None
    else:
        slug = tenant_label(host, _CAREERS_PAGE_DOMAIN, PLATFORM_LABELS)
    if not slug:
        return ()
    slug = slug.lower()
    return (Board(f"https://{MANATAL_API_HOST}/open/v3/career-page/{slug}/jobs/", slug),)
