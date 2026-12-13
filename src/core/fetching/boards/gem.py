"""Fetch listings from the Gem board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats.greenhouse import greenhouse_text
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting


def read_gem(url: str, company: str) -> list[JobPosting]:
    """GET https://api.gem.com/job_board/v0/{board}/job_posts/

    One reply holds every published posting with its text; there is no
    paging and no count. Its urls matched the board page's links one for one
    on Function Health (29) and Bilt (19) on 2026-10-16. A row is Greenhouse's
    job shape without the company.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    out = []
    for j in resp.json():
        p = posting_from_listing(
            company,
            j.get("title"),
            [(j.get("location") or {}).get("name")],
            j.get("absolute_url"),
            iso_posted_timestamp(j.get("first_published_at")),
            raw=j,
            description=greenhouse_text(j) if j.get("content") else "",
        )
        if p:
            out.append(p)
    return out


GEM_API = "api.gem.com"
GEM_BOARD = "/job_board/v0/"


def gem_board_of(url: str) -> tuple[Board, ...]:
    """The board a Gem page or posting names in its first path segment."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == GEM_API and parsed.path.startswith(GEM_BOARD):
        segments = url_segments(parsed.path.removeprefix(GEM_BOARD))
    elif host == "jobs.gem.com":
        segments = url_segments(parsed.path)
    else:
        return ()
    if not segments:
        return ()
    return (Board(f"https://{GEM_API}{GEM_BOARD}{segments[0]}/job_posts/", segments[0]),)
