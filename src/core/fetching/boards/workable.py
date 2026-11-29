"""Fetch listings from the Workable board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    iso_posted_timestamp,
    location_label,
    paced_post,
    posting_from_listing,
    tenant_label,
    url_segments,
)
from core.fetching.posting import JobPosting


def read_workable(url: str, company: str) -> list[JobPosting]:
    """POST https://apply.workable.com/api/v3/accounts/{account}/jobs

    Ten postings per reply, the next page named by a token in it; no page
    size parameter is honoured (limit, pageSize and size all tried
    2026-09-05). The posting's text is one more call per row, which the
    resolver makes.
    """
    account = urlparse(url).path.split("/accounts/", 1)[1].split("/")[0]
    body: dict = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
    out: list[JobPosting] = []
    while True:
        resp = paced_post(url, json=body)
        resp.raise_for_status()
        data = resp.json()
        page = data.get("results") or []
        for j in page:
            p = posting_from_listing(
                company,
                j.get("title"),
                [location_label(j.get("location") or {})],
                f"https://apply.workable.com/{account}/j/{j['shortcode']}/"
                if j.get("shortcode")
                else None,
                iso_posted_timestamp(j.get("published")),
                raw=j,
            )
            if p:
                out.append(p)
        token = data.get("nextPage")
        if not page or not token:
            return out
        body = {**body, "token": token}


WORKABLE_HOST = "apply.workable.com"
# Paths on the board host that are Workable's own, not an account.
_WORKABLE_NOT_ACCOUNTS = frozenset({"api", "j"})


def workable_board_of(url: str) -> tuple[Board, ...]:
    """The account a Workable board or posting names: the first path segment
    on apply.workable.com, the account in the API's path, or the subdomain of
    the older {account}.workable.com boards."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    segments = url_segments(parsed.path)
    if host == WORKABLE_HOST and segments[:3] == ["api", "v3", "accounts"] and len(segments) > 3:
        account = segments[3]
    elif host == WORKABLE_HOST and segments and segments[0] not in _WORKABLE_NOT_ACCOUNTS:
        account = segments[0]
    else:
        account = tenant_label(host, "workable.com", PLATFORM_LABELS | {"apply"}) or ""
    if not account:
        return ()
    return (Board(f"https://{WORKABLE_HOST}/api/v3/accounts/{account}/jobs", account),)
