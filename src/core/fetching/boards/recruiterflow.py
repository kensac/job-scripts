"""Fetch listings from the Recruiterflow board format.

A Recruiterflow careers page, `recruiterflow.com/<slug>/jobs`, carries its
whole list of open jobs in the page as `window.jobsList`: the same jobs
grouped three ways (by department, by group and by location), each with its
title, place, link and the time it was last opened, but no text.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    raise_for_board,
    url_segments,
)
from core.fetching.posting import JobPosting

RECRUITERFLOW_HOST = "recruiterflow.com"
RECRUITERFLOW_JOBS = re.compile(r"/([a-z0-9][a-z0-9_-]*)/jobs", re.IGNORECASE)
# The careers page and the widget page other sites embed both carry the list.
_BOARD_PAGES = frozenset({"jobs", "jobs-page-widget"})
_JOBS_LIST = re.compile(r"window\.jobsList\s*=\s*(\{.*?\});\s*$", re.MULTILINE | re.DOTALL)
# Read into the posting, or, for `details`, the other grouping's name.
_RECRUITERFLOW_READ = frozenset({"apply_link", "job_name", "details"})


def read_recruiterflow(url: str, company: str) -> list[JobPosting]:
    """GET https://recruiterflow.com/{slug}/jobs

    One page holding every open job in `window.jobsList`, unpaged and with
    no stated total: its rendered links matched the list's distinct jobs on
    Ekkiden (83) on 2026-12-14. A job filed under two locations is listed
    in each, so jobs are kept once by id. The list has no posting text, so
    each posting's text is left for its page, whose JSON-LD carries it. A
    slug Recruiterflow does not have answers 404.
    """
    if not RECRUITERFLOW_JOBS.fullmatch(urlparse(url).path):
        raise ValueError(f"not a Recruiterflow careers page: {url}")
    resp = paced_get(url)
    raise_for_board(resp)
    found = _JOBS_LIST.search(resp.text)
    if not found:
        raise ValueError(f"no Recruiterflow jobs list on {url}")
    groupings: dict[str, list] = json.loads(found.group(1))
    jobs: dict[int, dict] = {}
    for grouping in groupings.values():
        for _name, members in grouping:
            for job in members:
                jobs.setdefault(job["job_id"], job)
    # A job's `details` names it under the other grouping: its location in
    # the department grouping, its department in the location grouping. Its
    # places are the location groups that hold it, one per place the job
    # names ("Bengaluru, New Delhi, Gurgaon" is in three).
    places: dict[int, list[str]] = {}
    for name, members in groupings.get("location") or []:
        for job in members:
            places.setdefault(job["job_id"], []).append(name)
    departments = {
        job["job_id"]: name
        for name, members in groupings.get("department") or []
        for job in members
    }
    return [
        p
        for p in (
            _recruiterflow_posting(job, places.get(job_id, []), departments.get(job_id), company)
            for job_id, job in jobs.items()
        )
        if p
    ]


def _recruiterflow_posting(
    job: dict, places: list[str], department: str | None, company: str
) -> JobPosting | None:
    link = (job.get("apply_link") or "").split("?", 1)[0].strip("/")
    remote = job.get("remote_type") == "Remote" and "Remote" not in places
    raw = {k: v for k, v in job.items() if k not in _RECRUITERFLOW_READ}
    return posting_from_listing(
        company,
        job.get("job_name"),
        [*places, *(["Remote"] if remote else [])],
        f"https://{RECRUITERFLOW_HOST}/{link}" if link else None,
        iso_posted_timestamp(job.get("last_opened")),
        raw={**raw, "department": department},
        description="",
    )


def recruiterflow_board_of(url: str) -> tuple[Board, ...]:
    """The careers page of the Recruiterflow board a URL is on: the page
    itself, its widget page, or one of its jobs."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in (RECRUITERFLOW_HOST, f"www.{RECRUITERFLOW_HOST}"):
        return ()
    segments = url_segments(parsed.path)
    if len(segments) < 2 or segments[1].lower() not in _BOARD_PAGES:
        return ()
    slug = segments[0].lower()
    return (Board(f"https://{RECRUITERFLOW_HOST}/{slug}/jobs", slug),)
