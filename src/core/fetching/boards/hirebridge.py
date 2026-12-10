"""Fetch listings from the Hirebridge board format."""

from __future__ import annotations

import datetime
import json
from urllib.parse import parse_qs, urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import Board, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

# The careers site's list call is on the API host; every page of the site
# (the career center, a posting, the apply form) is on the recruit host and
# names the client in `cid`.
HIREBRIDGE_API = "hbapi.hirebridge.com"
HIREBRIDGE_LIST = "/careercenter/v2/GetJobListings"
_HIREBRIDGE_HOSTS = ("recruit.hirebridge.com", HIREBRIDGE_API)
# The career center asks in batches of 5,000 rows and asks again only when a
# batch comes back full; the reader does the same.
_HIREBRIDGE_BATCH = 5000
# The posting's own sections, kept as its text.
_HIREBRIDGE_SECTIONS = ("description", "skills", "extrainfo", "benefits")
# Bulk not kept in the raw record: the employer's boilerplate (the same on
# every posting), the internal board's copy of the text, and a nested copy
# of the sections.
_HIREBRIDGE_DROP = frozenset({*_HIREBRIDGE_SECTIONS, "jobintro", "descriptioninternal", "joblist"})


def hirebridge_board_of(url: str) -> tuple[Board, ...]:
    """The board any Hirebridge page belongs to, named by its `cid`."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in _HIREBRIDGE_HOSTS:
        return ()
    cid = next((v[0] for k, v in parse_qs(parsed.query).items() if k.lower() == "cid" and v), "")
    if not cid.isdigit():
        return ()
    return (Board(f"https://{HIREBRIDGE_API}{HIREBRIDGE_LIST}?cid={cid}", cid),)


def _hirebridge_posted(text: str | None) -> int:
    try:
        day = datetime.datetime.strptime(f"{text} +0000", "%m/%d/%Y %z")
    except TypeError, ValueError:
        return 0
    return int(day.timestamp())


def read_hirebridge(url: str, company: str) -> list[JobPosting]:
    """GET https://hbapi.hirebridge.com/careercenter/v2/GetJobListings?cid={cid}&language=en&startrow=&endrow=

    The call the career center makes: a JSON string whose content is the
    JSON list of postings, each with its whole text. A posting open in
    several places is one row per place, all with one `joblistid` and each
    naming every place; The Building People listed 304 rows for 185
    postings on 2026-11-28. The rows fold into one posting, kept at its
    details page without the row's place. It states no count. A cid no
    client has answers an empty list, as an empty board does, so the cid is
    only ever read off the client's own pages.
    """
    cid = parse_qs(urlparse(url).query).get("cid", [""])[0]
    rows: list[dict] = []
    start = 1
    while True:
        resp = paced_get(
            f"https://{HIREBRIDGE_API}{HIREBRIDGE_LIST}",
            params={
                "cid": cid,
                "language": "en",
                "startrow": str(start),
                "endrow": str(start + _HIREBRIDGE_BATCH - 1),
            },
        )
        resp.raise_for_status()
        batch = json.loads(resp.json())
        if not isinstance(batch, list):
            raise ValueError(f"not a Hirebridge listing: {str(batch)[:200]}")
        rows.extend(batch)
        if len(batch) < _HIREBRIDGE_BATCH:
            break
        start += _HIREBRIDGE_BATCH
    by_id: dict[str, dict] = {}
    for j in rows:
        by_id.setdefault(str(j.get("joblistid") or ""), j)
    out: list[JobPosting] = []
    for job_id, j in by_id.items():
        if not job_id:
            continue
        places = [p.strip() for p in (j.get("locations") or "").split(";")]
        title = j.get("jobtitle")
        p = posting_from_listing(
            company,
            title,
            places,
            f"https://recruit.hirebridge.com/v3/careercenter/v2/details.aspx?jid={job_id}&cid={cid}",
            _hirebridge_posted(j.get("publicdate")),
            raw={k: v for k, v in j.items() if k not in _HIREBRIDGE_DROP},
            description=join_posting_sections(
                title,
                "; ".join(x for x in places if x),
                *(clean_html(j.get(key) or "") for key in _HIREBRIDGE_SECTIONS),
            ),
        )
        if p:
            out.append(p)
    return out
