"""Fetch listings from the Lever board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats import (
    lever_text,
)
from core.fetching.boards.common import (
    Board,
    paced_get,
    posting_from_listing,
    raise_for_board,
    url_segments,
)
from core.fetching.posting import JobPosting


def read_lever(url: str, company: str) -> list[JobPosting]:
    """GET https://api.lever.co/v0/postings/{board}?mode=json

    One unpaged JSON list of every open posting, each with its text.
    """
    resp = paced_get(url)
    raise_for_board(resp)
    out = []
    for j in resp.json():
        cats = j.get("categories") or {}
        p = posting_from_listing(
            company,
            j.get("text"),
            cats.get("allLocations") or [cats.get("location")],
            j.get("hostedUrl"),
            int(j.get("createdAt") or 0) // 1000,
            raw=j,
            description=lever_text(j) if j.get("description") or j.get("lists") else "",
        )
        if p:
            out.append(p)
    return out


# The posting hosts and the API host that serves each region's boards.
LEVER_API = {"jobs.lever.co": "api.lever.co", "jobs.eu.lever.co": "api.eu.lever.co"}


def lever_board_of(url: str) -> tuple[Board, ...]:
    """The board a Lever page or posting names in its first path segment."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    segments = url_segments(parsed.path)
    if host in LEVER_API.values() and segments[:2] == ["v0", "postings"] and len(segments) > 2:
        api, board = host, segments[2]
    elif host in LEVER_API and segments:
        api, board = LEVER_API[host], segments[0]
    else:
        return ()
    return (Board(f"https://{api}/v0/postings/{board}?mode=json", board),)
