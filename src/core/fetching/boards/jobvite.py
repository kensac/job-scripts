"""Fetch listings from the Jobvite board format."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    BoardNotFound,
    paced_get,
    parse_board_xml,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

# The listings URL is the careers page, jobs.jobvite.com/{slug}/jobs.
JOBVITE_BOARD = re.compile(r"/([^/]+)/jobs/?")
# The fields kept as the raw record. A row also names its hiring team, its
# referral bonus plan and its agency access, which are not the posting's.
_JOBVITE_FIELDS = (
    "id",
    "requisitionid",
    "title",
    "category",
    "jobtype",
    "region",
    "location",
    "date",
    "parentId",
)
# The careers page names the company id the feed is keyed by, in the
# `companyEId` its scripts are configured with. Both page generations seen
# carry it (Nutanix, Metropolitan Transportation Authority, 2026-11-01).
_JOBVITE_COMPANY_ID = re.compile(r"companyEId:\s*'([A-Za-z0-9]+)'")


def _jobvite_posted(text: str | None) -> int:
    try:
        day = datetime.datetime.strptime(f"{text} +0000", "%m/%d/%Y %z")
    except ValueError:
        return 0
    return int(day.timestamp())


def read_jobvite(url: str, company: str) -> list[JobPosting]:
    """GET https://jobs.jobvite.com/{slug}/jobs, then
    GET https://app.jobvite.com/CompanyJobs/Xml.aspx?c={company id}

    The feed is keyed by a company id, which only the careers page names, and
    its rows link app.jobvite.com, which redirects to
    jobs.jobvite.com/careers/{slug}/job/{id}; so the page is read for the id
    and the slug comes from the listings URL. The feed holds every open
    posting with its whole text, unpaged and with no count. A posting open in
    several places is one row per place: the first with the posting's id, the
    rest `{id}-{suffix}` with a `parentId`, all linking the one posting. On
    Nutanix on 2026-11-01 that was 392 rows and 270 ids, and the site's
    search listed the same 270 ids, as it listed MTA's 322.

    A slug Jobvite does not know redirects off jobs.jobvite.com, which is
    `BoardNotFound`.

    app.jobvite.com answered 429 after seven feeds read two seconds apart
    (2026-11-01). Every Jobvite listings URL is on jobs.jobvite.com, so the
    one pace key backs all of them off together.
    """
    slug = JOBVITE_BOARD.fullmatch(urlparse(url).path)
    if not slug:
        raise ValueError(f"not a Jobvite careers page: {url}")
    page = paced_get(url, headers={"Accept": "text/html"})
    page.raise_for_status()
    if urlparse(page.url).netloc.lower() != JOBVITE_HOST:
        # A slug Jobvite does not know redirects to its job seeker support
        # page, www.jobvite.com/support/job-seeker-support?invalid=1: Point of
        # Rental's, which had pulled until 2026-12-01 (2026-12-08).
        raise BoardNotFound(page, f"{url} redirected to {page.url}")
    company_id = _JOBVITE_COMPANY_ID.search(page.text)
    if not company_id:
        raise ValueError(f"no Jobvite company id on {url}")
    resp = paced_get(
        f"https://app.jobvite.com/CompanyJobs/Xml.aspx?c={company_id.group(1)}",
        headers={"Accept": "text/xml"},
    )
    resp.raise_for_status()
    root = parse_board_xml(resp.content)
    if root.tag != "result":
        raise ValueError(f"not a Jobvite feed: {resp.content[:200]!r}")
    rows: dict[str, dict] = {}
    places: dict[str, list[str]] = {}
    texts: dict[str, str] = {}
    for job in root.iterfind("job"):
        job_id = (job.findtext("id") or "").split("-", 1)[0]
        if not job_id:
            continue
        raw = {key: job.findtext(key) for key in _JOBVITE_FIELDS}
        rows.setdefault(job_id, raw)
        texts.setdefault(job_id, clean_html(job.findtext("description") or ""))
        places.setdefault(job_id, []).append(raw.get("location") or "")
    out: list[JobPosting] = []
    for job_id, raw in rows.items():
        where = list(dict.fromkeys(x for x in places[job_id] if x))
        p = posting_from_listing(
            company,
            raw.get("title"),
            where,
            f"https://jobs.jobvite.com/{slug.group(1)}/job/{job_id}",
            _jobvite_posted(raw.get("date")),
            raw=raw,
            description=join_posting_sections(raw.get("title"), "; ".join(where), texts[job_id]),
        )
        if p:
            out.append(p)
    return out


JOBVITE_HOST = "jobs.jobvite.com"
# Paths on jobs.jobvite.com that are Jobvite's own, not a company's slug.
# `careers` is a prefix older links carry before the slug.
_JOBVITE_NOT_SLUGS = frozenset({"careers", "api", "static", "assets"})


def jobvite_board_of(url: str) -> tuple[Board, ...]:
    """The careers page a Jobvite page or posting belongs to."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != JOBVITE_HOST:
        return ()
    segments = url_segments(parsed.path)
    if segments[:1] == ["careers"]:
        segments = segments[1:]
    if not segments or segments[0] in _JOBVITE_NOT_SLUGS:
        return ()
    return (Board(f"https://{JOBVITE_HOST}/{segments[0]}/jobs", segments[0]),)
