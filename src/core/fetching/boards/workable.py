"""Fetch listings from the Workable board format."""

from __future__ import annotations

import datetime
from urllib.parse import urlparse

from core.fetching.ats.workable import workable_text
from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    location_label,
    paced_get,
    posting_from_listing,
    tenant_label,
    url_segments,
)
from core.fetching.posting import JobPosting


def read_workable(url: str, company: str) -> list[JobPosting]:
    """GET https://apply.workable.com/api/v1/widget/accounts/{account}?details=true

    The listings URL names the account in the paged search's path
    (`/api/v3/accounts/{account}/jobs`); the reader asks the account's
    widget feed instead. One unpaged reply holds every published posting
    with its whole text: the description, requirements and benefits that
    the resolver's detail call returns as three fields, here one HTML body
    with a heading before each of the last two (umbra-1 CEE6417780,
    2026-12-07). The search answers ten postings a reply and no text, so a
    pull of a 232-posting board was 24 requests and each new posting one
    more for its text; that volume, with the pulls of #2190, had every fleet
    address refused by Workable on 2026-12-06 (429, "Access is temporarily
    blocked", Retry-After about 8 hours). The feed's postings matched the
    search's one for one on umbra-1 (26), natilus (10) and valsoft-corp
    (232) on 2026-12-07, so a pull is authoritative.

    The feed repeats a posting once per place, the rows differing only in
    the place; they fold by shortcode into one posting with every place the
    employer shows.
    """
    account = urlparse(url).path.split("/accounts/", 1)[1].split("/")[0]
    resp = paced_get(f"https://{WORKABLE_HOST}/api/v1/widget/accounts/{account}?details=true")
    resp.raise_for_status()
    rows: dict[str, dict] = {}
    places: dict[str, list[dict]] = {}
    for row in resp.json().get("jobs") or []:
        shortcode = row.get("shortcode")
        if not shortcode:
            continue
        rows.setdefault(shortcode, row)
        seen = places.setdefault(shortcode, [])
        seen.extend(p for p in row.get("locations") or [] if p not in seen)
    out: list[JobPosting] = []
    for shortcode, row in rows.items():
        shown = [p for p in places[shortcode] if not p.get("hidden")]
        p = posting_from_listing(
            company,
            row.get("title"),
            [location_label(place) for place in shown],
            f"https://{WORKABLE_HOST}/{account}/j/{shortcode}/",
            _posted(row.get("published_on")),
            raw={**row, "locations": places[shortcode]},
            description=workable_text(
                {
                    "title": row.get("title"),
                    "location": shown[0] if shown else {},
                    "description": row.get("description"),
                }
            )
            if row.get("description")
            else "",
        )
        if p:
            out.append(p)
    return out


def _posted(day: str | None) -> int:
    """The feed's publication day (2026-08-27) as epoch seconds at its UTC
    midnight; 0 when the row has none."""
    if not day:
        return 0
    published = datetime.date.fromisoformat(day)
    return int(datetime.datetime.combine(published, datetime.time(), datetime.UTC).timestamp())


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
