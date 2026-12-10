"""Fetch listings from the Curately board format."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    paced_post,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

# A client's job search is careers.curately.ai/<short name>/find-jobs, and
# each posting /jobs/<short name>/apply-job/<job id>/<title>.
CURATELY_HOST = "careers.curately.ai"
CURATELY_SEARCH = "find-jobs"
_CURATELY_POSTING = "jobs"
_CURATELY_APPLY = ("apply-job", "apply-jobs")
# A short name is the client's code: letters and digits, as askconsulting.
_CURATELY_SHORT_NAME = re.compile(r"[A-Za-z0-9]+")
# The API the search page's script calls: the short name to the client id,
# then the search keyed by that id.
_CURATELY_API = "https://api.curately.ai/QADemoCurately/"
# The search page asks for postings opened in the last 180 days; a bound
# past any posting's age asks for every open one, as an empty search on the
# page would if it had no default (ASK Consulting: 1,729 at 180 days, 2,069
# at 3,650 and at 100,000 days, 2026-11-28).
_CURATELY_DAYS_BACK = "36500"
# The search answers 20 rows a page at offset `next`, and nothing at an
# offset of 1,000 or more, whatever the stated total (ASK Consulting stated
# 2,069 and answered offsets 0 to 980, 2026-11-28). A board stating more
# than the window is read to the window and reported partial.
_CURATELY_WINDOW = 1000
# workType as the page names it.
_CURATELY_WORK_TYPES = {"1": "Remote", "2": "Hybrid", "3": "On-site"}


def curately_board_of(url: str) -> tuple[Board, ...]:
    """The job search a Curately careers page or posting belongs to."""
    parsed = urlparse(url)
    if parsed.netloc.lower() != CURATELY_HOST:
        return ()
    segments = url_segments(parsed.path)
    if len(segments) >= 2 and segments[1] == CURATELY_SEARCH:
        short = segments[0]
    elif len(segments) >= 3 and segments[0] == _CURATELY_POSTING and segments[2] in _CURATELY_APPLY:
        short = segments[1]
    else:
        return ()
    if not _CURATELY_SHORT_NAME.fullmatch(short):
        return ()
    short = short.lower()
    return (Board(f"https://{CURATELY_HOST}/{short}/{CURATELY_SEARCH}", short),)


def _curately_posted(text: str | None) -> int:
    try:
        moment = datetime.datetime.strptime(f"{text} +0000", "%Y-%m-%d %H:%M:%S.%f %z")
    except TypeError, ValueError:
        return 0
    return int(moment.timestamp())


def _curately_search(client_id: str, offset: int) -> dict:
    resp = paced_post(
        f"{_CURATELY_API}sovrenjobsearch",
        json={
            "query": "",
            "city": "",
            "state": "",
            "zipcode": "",
            "radius": "30",
            "daysback": _CURATELY_DAYS_BACK,
            "jobHours": "",
            "isRemote": "",
            "jobType": "",
            "clientids": client_id,
            "next": offset,
            "type": "",
        },
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("Success") or not isinstance(data.get("List"), list):
        raise ValueError(f"not a Curately search: {str(data)[:200]}")
    return data


def read_curately(url: str, company: str) -> list[JobPosting]:
    """GET https://api.curately.ai/QADemoCurately/getByShortName/{short name}
    POST https://api.curately.ai/QADemoCurately/sovrenjobsearch

    The two calls the job search page makes: the client's id, then its
    open postings newest first, each with its text, and `TotalSize` on
    every page. A short name no client has answers Error 403, which fails
    the pull. The pull is complete when it holds `TotalSize` distinct
    postings; a board past the search's window is partial. Rows name the
    staffing firm that posts them, not the employer it hires for, so the
    source names the company.
    """
    short = url_segments(urlparse(url).path)[0]
    resp = paced_get(f"{_CURATELY_API}getByShortName/{short}")
    resp.raise_for_status()
    client = resp.json()
    if not client.get("Success") or not client.get("clientId"):
        raise ValueError(f"no Curately client {short}: {str(client)[:200]}")
    client_id = str(client["clientId"])
    rows: dict[str, dict] = {}
    total = 0
    offset = 0
    while offset < _CURATELY_WINDOW:
        data = _curately_search(client_id, offset)
        if not offset:
            total = int(data.get("TotalSize") or 0)
        page = data["List"]
        if not page:
            break
        # A page can repeat rows a shifted sort already gave; the walk goes
        # on by offset and the count below says whether it saw them all.
        rows.update((str(j.get("jobId")), j) for j in page)
        offset += len(page)
        if len(rows) >= total:
            break
    out: list[JobPosting] = []
    for job_id, j in rows.items():
        title = j.get("jobTitle")
        place = ", ".join(
            str(j[k]).strip() for k in ("workCity", "workState") if str(j.get(k) or "").strip()
        )
        work = _CURATELY_WORK_TYPES.get(str(j.get("workType")), "")
        places = [place, *([work] if work == "Remote" else [])]
        posting = j.get("atsPostingUrl") or (
            f"https://{CURATELY_HOST}/{_CURATELY_POSTING}/{j.get('clientShortName') or short}/"
            f"{_CURATELY_APPLY[0]}/{job_id}/{re.sub(r'\s+', '-', (title or '').strip())}"
        )
        p = posting_from_listing(
            company,
            title,
            places,
            posting,
            _curately_posted(j.get("createDate")),
            raw={k: v for k, v in j.items() if k != "publicJobDescr"},
            description=join_posting_sections(
                title,
                "; ".join(x for x in places if x),
                clean_html(j.get("publicJobDescr") or ""),
            ),
        )
        if p:
            out.append(p)
    if len(rows) != total:
        raise PartialPull(out)
    return out
