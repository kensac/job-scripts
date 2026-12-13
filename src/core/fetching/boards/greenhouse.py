"""Fetch listings from the Greenhouse board format."""

from __future__ import annotations

from urllib.parse import urlparse

from core.fetching.ats.greenhouse import greenhouse_text
from core.fetching.boards.common import (
    Board,
    iso_posted_timestamp,
    paced_get,
    posting_from_listing,
    query_value,
    raise_for_board,
    url_segments,
    with_query_parameters,
)
from core.fetching.posting import JobPosting


def read_greenhouse(url: str, company: str) -> list[JobPosting]:
    """GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs

    One unpaged call; `content=true` returns every posting's text in it, so
    nothing downstream has to fetch the posting to read it.
    """
    resp = paced_get(with_query_parameters(url, content="true"))
    raise_for_board(resp)
    out = []
    for j in resp.json().get("jobs", []):
        location = (j.get("location") or {}).get("name") or ""
        p = posting_from_listing(
            j.get("company_name") or company,
            j.get("title"),
            location.split(";"),
            j.get("absolute_url"),
            iso_posted_timestamp(j.get("first_published")),
            raw=j,
            description=greenhouse_text(j) if j.get("content") else "",
        )
        if p:
            out.append(p)
    return out


GREENHOUSE_API = "boards-api.greenhouse.io"
# The hosts a Greenhouse board is published on: the hosted board, its newer
# job-boards host, and the API the listings URL reads. The EU region's boards
# are served by its own API host, which the format does not read.
_GREENHOUSE_HOSTS = ("boards.greenhouse.io", "job-boards.greenhouse.io", GREENHOUSE_API)
# First path segments that are Greenhouse's own pages, not a board token.
_GREENHOUSE_NOT_BOARDS = frozenset({"embed", "v1", "favicon.ico", "assets"})


def greenhouse_board_of(url: str) -> tuple[Board, ...]:
    """The board a Greenhouse page, posting or embed names: the first path
    segment, `for=` on an embed, or the token in the API's path."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in _GREENHOUSE_HOSTS:
        return ()
    segments = url_segments(parsed.path)
    if segments[:2] == ["v1", "boards"] and len(segments) > 2:
        token = segments[2]
    elif segments[:1] == ["embed"]:
        token = query_value(parsed.query, "for")
    else:
        token = segments[0] if segments and segments[0] not in _GREENHOUSE_NOT_BOARDS else ""
    if not token or "." in token:
        return ()
    token = token.lower()
    return (Board(f"https://{GREENHOUSE_API}/v1/boards/{token}/jobs", token),)
