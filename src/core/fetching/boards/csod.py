"""Fetch listings from the Cornerstone OnDemand (csod) career site format."""

from __future__ import annotations

import datetime

from core.fetching.ats.csod import (
    CsodSession,
    csod_listings_url,
    csod_posting_url,
    csod_session,
    csod_site,
)
from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    paced_post,
    posting_from_listing,
)
from core.fetching.posting import JobPosting

# 100 rows a page read Linde's 722 whole in eight pages (2026-12-13); 1,000
# answered all 722 in one, so the search has no smaller ceiling.
_CSOD_ROWS = 100


def _search_body(site: int, session: CsodSession, page: int) -> dict:
    """The body the career site's search sends, every field of it. Without
    `careerSitePageId` and the empty filters the search answers 200 with
    `totalCount` 0 and no rows, which reads as an empty board (2026-12-13)."""
    return {
        "careerSiteId": site,
        "careerSitePageId": site,
        "pageNumber": page,
        "pageSize": _CSOD_ROWS,
        "cultureId": session.culture_id,
        "cultureName": session.culture_name,
        "searchText": "",
        "states": [],
        "countryCodes": [],
        "cities": [],
        "placeID": "",
        "radius": None,
        "postingsWithinDays": None,
        "customFieldCheckboxKeys": [],
        "customFieldDropdowns": [],
        "customFieldRadios": [],
    }


def _posted(value: str | None, culture_name: str) -> int:
    """`postingEffectiveDate` as epoch seconds. The search writes it in the
    culture it was asked in (`12/11/2026` in en-US, `2026-12-11` in fr-CA),
    so only those two spellings are read; any other is undated."""
    patterns = ("%Y-%m-%d", "%m/%d/%Y") if culture_name == "en-US" else ("%Y-%m-%d",)
    for pattern in patterns:
        try:
            day = datetime.datetime.strptime(value or "", pattern).replace(tzinfo=datetime.UTC)
        except ValueError:
            continue
        return int(day.timestamp())
    return 0


def _place(location: dict) -> str:
    return ", ".join(str(location[k]) for k in ("city", "state", "country") if location.get(k))


def read_csod(url: str, company: str) -> list[JobPosting]:
    """POST {cloud}rec-job-search/external/jobs

    The search a csod career site
    (`https://<corp>.csod.com/ux/ats/careersite/<site>/home`) makes, on the
    regional cloud its page names, with the bearer token the page carries.
    `pageNumber` is one-based, every page states `totalCount`, and a page
    past the last is empty; a pull holding fewer distinct requisitions than
    the first page's count is partial. Rows name no employer, and their
    `externalDescription` is the description section alone with its markup
    stripped, not the posting, so no text is stored and the `csod` resolver
    reads the whole job ad.
    """
    site = csod_site(url)
    if site is None or site[2] is not None:
        raise ValueError(f"{url} names no csod career site")
    corp, site_id, _ = site
    session = csod_session(paced_get, corp, site_id)
    if session is None:
        raise ValueError(f"{url}: the career site's page carried no token")
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    read = 0
    page_number = 1
    while True:
        resp = paced_post(
            f"{session.cloud}rec-job-search/external/jobs",
            json=_search_body(site_id, session, page_number),
            headers={"Authorization": f"Bearer {session.token}"},
        )
        resp.raise_for_status()
        body = resp.json()
        data = body.get("data")
        if body.get("status") != "Success" or not isinstance(data, dict):
            raise ValueError(f"{url}: the search answered {body.get('status')!r}")
        if stated is None:
            stated = int(data["totalCount"])
        page = data.get("requisitions") or []
        for row in page:
            req = row.get("requisitionId")
            posting = posting_from_listing(
                company,
                row.get("displayJobTitle"),
                [_place(loc) for loc in row.get("locations") or []],
                csod_posting_url(corp, site_id, str(req)) if req else None,
                _posted(row.get("postingEffectiveDate"), session.culture_name),
                raw=row,
            )
            if posting:
                seen[posting.url] = posting
        read += len(page)
        if not page or read >= stated:
            break
        page_number += 1
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


def csod_board_of(url: str) -> tuple[Board, ...]:
    """The career site a csod page or posting is on."""
    site = csod_site(url)
    if site is None:
        return ()
    corp, site_id, _ = site
    return (Board(csod_listings_url(corp, site_id), corp),)
