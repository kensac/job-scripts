"""Fetch listings from the Rippling board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    url_segments,
    with_query_parameters,
)
from core.fetching.posting import JobPosting

# The listings URL is the board's jobs endpoint, never its public page.
RIPPLING_BOARD = re.compile(r"/api/v2/board/[^/]+/jobs/?")
# The largest pageSize the board answers; 1,001 is a 400 (2026-10-16).
_RIPPLING_PAGE = 1000


def read_rippling(url: str, company: str) -> list[JobPosting]:
    """GET https://ats.rippling.com/api/v2/board/{board}/jobs?page=&pageSize=

    A row is one posting at one place: a posting open in three cities is
    three rows with one id, and `totalItems` counts rows (Loop: 44 rows, 24
    postings, 2026-10-16). Pages are zero-based, every page states the count,
    and a page past the end is empty. Rows carry no text, company or date;
    the resolver reads them from the posting.
    """
    by_id: dict[str, dict] = {}
    places: dict[str, list[str]] = {}
    rows = page = 0
    total = None
    while total is None or rows < total:
        resp = paced_get(with_query_parameters(url, page=str(page), pageSize=str(_RIPPLING_PAGE)))
        resp.raise_for_status()
        data = resp.json()
        total = data["totalItems"] if total is None else total
        items = data.get("items") or []
        if not items:
            break
        for j in items:
            by_id.setdefault(j["id"], j)
            places.setdefault(j["id"], []).extend(
                loc.get("name") for loc in j.get("locations") or []
            )
        rows += len(items)
        page += 1
    out = []
    for job_id, j in by_id.items():
        p = posting_from_listing(
            company, j.get("name"), list(dict.fromkeys(places[job_id])), j.get("url"), 0, raw=j
        )
        if p:
            out.append(p)
    if rows < total:
        raise PartialPull(out)
    return out


RIPPLING_HOST = "ats.rippling.com"
# The older board API on api.rippling.com, which names the same board.
_RIPPLING_OLD_BOARD = "/platform/api/ats/v1/board/"
# Path prefixes a board page can carry before its board: a locale (en-GB) or
# the embed frame.
_RIPPLING_PREFIX = re.compile(r"[a-z]{2}-[A-Z]{2}|embed")


def rippling_board_of(url: str) -> tuple[Board, ...]:
    """The board a Rippling page, posting or older API URL names."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host == "api.rippling.com" and parsed.path.startswith(_RIPPLING_OLD_BOARD):
        segments = url_segments(parsed.path.removeprefix(_RIPPLING_OLD_BOARD))
    elif host == RIPPLING_HOST:
        segments = url_segments(parsed.path)
        if segments[:3] == ["api", "v2", "board"]:
            segments = segments[3:]
        while segments and _RIPPLING_PREFIX.fullmatch(segments[0]):
            segments = segments[1:]
    else:
        return ()
    if not segments or segments[0] == "api":
        return ()
    return (Board(f"https://{RIPPLING_HOST}/api/v2/board/{segments[0]}/jobs", segments[0]),)


# Rippling's embed script frames the board its container names, on an
# employer's own page: <div id="rr-job-board" data-job-board-id="{board}">
# beside static-assets.ripplingcdn.com/ats/embeds/job-board.v1.js, which
# frames ats.rippling.com/embed/{board}/jobs (Avicado, 2026-11-28).
_RIPPLING_EMBED = "ripplingcdn.com/ats/embeds/job-board"
_RIPPLING_EMBED_BOARD = re.compile(r"""data-job-board-id\s*=\s*["']([^"'/\s]+)["']""")


def rippling_board_on_page(url: str, html: str) -> tuple[Board, ...]:
    """The board a page's Rippling embed names."""
    if _RIPPLING_EMBED not in html:
        return ()
    return tuple(
        Board(f"https://{RIPPLING_HOST}/api/v2/board/{board}/jobs", board)
        for board in dict.fromkeys(_RIPPLING_EMBED_BOARD.findall(html))
    )
