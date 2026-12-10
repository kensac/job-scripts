"""Fetch listings from the Comeet board format."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import (
    Board,
    location_label,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

COMEET_HOST = "www.comeet.com"
# Comeet serves the same hosted pages on comeet.co, which employer sites
# also link.
_COMEET_HOSTS = (COMEET_HOST, "comeet.com", "www.comeet.co", "comeet.co")
# A company's hosted careers page is /jobs/<slug>/<company uid>; the uid is
# two hex groups (1A.007, 2B.00B). Both are needed: a wrong slug for a real
# uid redirects to Comeet's home page (2026-11-28).
_COMEET_UID = r"[0-9A-Fa-f]{2}\.[0-9A-Fa-f]{3}"
COMEET_BOARD = re.compile(rf"/jobs/([a-z0-9_-]+)/({_COMEET_UID})")
# The hosted page hands its script every published position, with its text,
# in one assignment.
_COMEET_POSITIONS = re.compile(r"\bCOMPANY_POSITIONS_DATA\s*=\s*")


def comeet_board_of(url: str) -> tuple[Board, ...]:
    """The hosted careers page a Comeet careers page or posting belongs to."""
    parsed = urlparse(url)
    if parsed.netloc.lower() not in _COMEET_HOSTS:
        return ()
    segments = url_segments(parsed.path)
    if len(segments) < 3 or segments[0] != "jobs":
        return ()
    slug, uid = segments[1].lower(), segments[2].upper()
    if not COMEET_BOARD.fullmatch(f"/jobs/{slug}/{uid}"):
        return ()
    return (Board(f"https://{COMEET_HOST}/jobs/{slug}/{uid}", slug),)


def _comeet_places(position: dict) -> list[str]:
    """The city the position is in, or the office's name where no city is
    given; the name alone is often an office (Atlanta HQ), not a place."""
    loc = position.get("location") or {}
    place = location_label(
        {"city": loc.get("city"), "region": loc.get("state"), "country": loc.get("country")}
    )
    places = [place or loc.get("name") or ""]
    if loc.get("is_remote") or position.get("workplace_type") == "Remote":
        places.append("Remote")
    return places


def read_comeet(url: str, company: str) -> list[JobPosting]:
    """GET https://www.comeet.com/jobs/{slug}/{company uid}

    The company's hosted careers page, which carries every published
    position, with its text, as the script's `COMPANY_POSITIONS_DATA`: one
    unpaged reply with no count. A position open in several places is one
    row per place, each with its own uid and page. Rows carry the time the
    position was last updated, not when it opened, so no date is kept.
    Measured 2026-11-28: IRONSCALES 13, Merit Financial Advisors 27. An
    unknown company redirects to Comeet's home page, which carries no
    positions and fails the pull. A position marked internal is for
    employees and is skipped.
    """
    resp = paced_get(url, headers={"Accept": "text/html"})
    resp.raise_for_status()
    found = _COMEET_POSITIONS.search(resp.text)
    if not found:
        raise ValueError(f"no Comeet positions on {url}")
    positions, _ = json.JSONDecoder().raw_decode(resp.text, found.end())
    if not isinstance(positions, list):
        raise ValueError(f"Comeet positions on {url} are not a list")
    out: list[JobPosting] = []
    for j in positions:
        if j.get("is_internal"):
            continue
        title = j.get("name")
        places = _comeet_places(j)
        details = (j.get("custom_fields") or {}).get("details") or []
        p = posting_from_listing(
            company,
            title,
            places,
            j.get("url_comeet_hosted_page") or j.get("url_active_page"),
            0,
            raw={k: v for k, v in j.items() if k != "custom_fields"},
            description=join_posting_sections(
                title,
                "; ".join(x for x in places if x),
                *(clean_html(str(d.get("value") or "")) for d in details),
            ),
        )
        if p:
            out.append(p)
    return out
