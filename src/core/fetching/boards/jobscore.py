"""Fetch listings from the JobScore board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    location_label,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

JOBSCORE_HOST = "careers.jobscore.com"
# The feed of one company, keyed by the company code every JobScore page
# names: careers.jobscore.com/careers/<code>, /jobs/<code> (which redirects
# there) and the embed's widgets.jobscore.com/jobs/<code>/widget.js.
JOBSCORE_FEED = re.compile(r"/jobs/([a-z0-9_-]+)/feed\.json")
_JOBSCORE_HOSTS = (JOBSCORE_HOST, "widgets.jobscore.com")
_JOBSCORE_CODE = re.compile(r"[a-z0-9_-]+")
# The first path segments under which a page names a company code.
_JOBSCORE_SECTIONS = frozenset({"careers", "jobs"})


def jobscore_board_of(url: str) -> tuple[Board, ...]:
    """The feed of the company a JobScore careers page, posting or embed names."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in _JOBSCORE_HOSTS:
        return ()
    segments = url_segments(parsed.path.lower())
    if len(segments) < 2 or segments[0] not in _JOBSCORE_SECTIONS:
        return ()
    code = segments[1].removesuffix(".json")
    if not _JOBSCORE_CODE.fullmatch(code):
        return ()
    return (Board(f"https://{JOBSCORE_HOST}/jobs/{code}/feed.json", code),)


def read_jobscore(url: str, company: str) -> list[JobPosting]:
    """GET https://careers.jobscore.com/jobs/{company code}/feed.json

    The company's job feed: every open posting in one unpaged reply with
    its whole text and opening date, and no count. Finalsite's feed held
    its careers page's 13 postings one for one on 2026-11-28. A code no
    company has answers 404.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError(f"not a JobScore feed: {str(data)[:200]}")
    out: list[JobPosting] = []
    for j in data["jobs"]:
        title = " ".join(str(j.get("title") or "").split())
        place = j.get("location") or location_label(
            {"city": j.get("city"), "region": j.get("state"), "country": j.get("country")}
        )
        detail = j.get("detail_url") or ""
        p = posting_from_listing(
            company,
            title,
            [place],
            # The feed tags its links with its own referrer, which is not the posting.
            detail.split("?", 1)[0] or None,
            iso_posted_timestamp(j.get("opened_date")),
            raw=j,
            description=join_posting_sections(title, place, clean_html(j.get("description") or "")),
        )
        if p:
            out.append(p)
    return out
