"""Fetch listings from the ADP Recruiting Management (MyJobs) board format."""

from __future__ import annotations

from core.fetching.ats.adp_myjobs import (
    MYJOBS_API,
    MYJOBS_TZ,
    myjobs_listings_url,
    myjobs_place,
    myjobs_posting_url,
    myjobs_site,
    myjobs_token,
)
from core.fetching.boards.common import Board, PartialPull, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

# The fields a row is read for; the page asks for these and the text.
_MYJOBS_FIELDS = "reqId,jobTitle,publishedJobTitle,clientRequisitionID,requisitionLocations"
# 100 rows a page read every site measured whole (ADP 951, Lincare 660,
# Casey's 295, 2026-12-13); ADP's site answered 502 to 1,000.
_MYJOBS_ROWS = 100


def read_adp_myjobs(url: str, company: str) -> list[JobPosting]:
    """GET https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/apply-custom-filters

    The search a MyJobs career site (`https://myjobs.adp.com/<site>/cx`)
    makes. Every call carries the `myJobsToken` the site's public
    configuration hands its page, so a pull first reads that. `$skip` is
    zero-based and every page states `count`; a pull holding fewer distinct
    requisitions than the first page's count is partial. Rows name no
    employer. They carry the description and qualifications but not the pay
    range or the tenant's other fields the posting page shows, so no text is
    stored and the `adp_myjobs` resolver reads the whole posting.
    """
    site = myjobs_site(url)
    if site is None:
        raise ValueError(f"{url} names no MyJobs career site")
    name, keys = site
    token = myjobs_token(paced_get, name, keys)
    if token is None:
        raise ValueError(f"{url}: the career site handed out no token")
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    skip = 0
    while True:
        resp = paced_get(
            f"{MYJOBS_API}/apply-custom-filters",
            params={
                "$select": _MYJOBS_FIELDS,
                "$top": _MYJOBS_ROWS,
                "$skip": skip,
                "$filter": "",
                "tz": MYJOBS_TZ,
            },
            headers={"myJobsToken": token},
        )
        resp.raise_for_status()
        data = resp.json()
        page = data.get("jobRequisitions") or []
        if stated is None:
            stated = int(data["count"])
        for row in page:
            posting = posting_from_listing(
                company,
                row.get("publishedJobTitle") or row.get("jobTitle"),
                [myjobs_place(loc) for loc in row.get("requisitionLocations") or []],
                myjobs_posting_url(name, keys, row["reqId"]) if row.get("reqId") else None,
                0,
                raw=row,
            )
            if posting:
                seen[posting.url] = posting
        skip += len(page)
        if not page or skip >= stated:
            break
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


def adp_myjobs_board_of(url: str) -> tuple[Board, ...]:
    """The career site a MyJobs page or posting is on."""
    site = myjobs_site(url)
    if site is None:
        return ()
    name, keys = site
    return (Board(myjobs_listings_url(name, keys), name),)
