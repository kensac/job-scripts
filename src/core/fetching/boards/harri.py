"""Fetch listings from the Harri board format."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    location_label,
    paced_get,
    paced_post,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

# A career portal is harri.com/<slug>; its page is a script shell whose
# calls go to the gateway, which names the brand behind a slug at
# /core/api/v1/profile/slug/<slug> and searches its postings.
HARRI_SITES = ("harri.com", "www.harri.com")
HARRI_GATEWAY = "gateway.harri.com"
HARRI_PROFILE = "/core/api/v1/profile/slug/"
_HARRI_SEARCH = f"https://{HARRI_GATEWAY}/core/api/v1/harri_search/search_jobs"
# A slug as the portal's links spell one: letters, digits, hyphens and
# underscores. The gateway reads it without case (Via313-careers and
# via313-careers named one brand on 2026-11-28), so it is kept in lower case.
HARRI_SLUG = re.compile(r"[A-Za-z0-9_-]+")
# The search is Elasticsearch's: it answers up to 10,000 rows from one
# request and, asked for more, answers no rows with the true `hits`
# (2026-11-28). The portal pages by `start` under a publish-date sort that
# ties, so the reader asks for the whole window at once instead.
_HARRI_WINDOW = 10000


def harri_board_of(url: str) -> tuple[Board, ...]:
    """The portal a harri.com/<slug> page or its profile call names. A
    posting (harri.com/<store>/job/<id>-<title>) names the store it is
    filed under, not the portal that lists it, so it names no board."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    segments = url_segments(parsed.path)
    if host == HARRI_GATEWAY and parsed.path.startswith(HARRI_PROFILE):
        segments = url_segments(parsed.path.removeprefix(HARRI_PROFILE))
    elif host not in HARRI_SITES:
        return ()
    if len(segments) != 1 or not HARRI_SLUG.fullmatch(segments[0]):
        return ()
    slug = segments[0].lower()
    return (Board(f"https://{HARRI_GATEWAY}{HARRI_PROFILE}{slug}", slug),)


def _harri_posted(text: str | None) -> int:
    if not text:
        return 0
    return int(datetime.datetime.fromisoformat(text).timestamp())


def _harri_posting_url(job: dict) -> str | None:
    """The posting's page as the portal links it: the store's slug, then
    the id and the title, runs of other characters made one hyphen, in lower
    case (the portal's `jobUrl` filter, 2026-11-28)."""
    store = (job.get("brand") or {}).get("slug")
    title = job.get("aliasPosition") or (job.get("position") or {}).get("name") or ""
    if not store or not job.get("id"):
        return None
    words = re.sub(r"[^a-zA-Z0-9_\-.]+", " ", f"{job['id']} {title}").strip()
    return f"https://harri.com/{store}/job/{re.sub(r'\s+', '-', words).lower()}"


def read_harri(url: str, company: str) -> list[JobPosting]:
    """GET https://gateway.harri.com/core/api/v1/profile/slug/{slug}, then
    POST https://gateway.harri.com/core/api/v1/harri_search/search_jobs

    The two calls the portal makes: the slug names a brand id, and the
    search lists every posting of the brand and its stores with `hits`, the
    count. A slug no brand has answers 400 "Slug not found"; a store's own
    slug names a brand whose portal is off. Rows name the store
    ("100125 - Swig Hurricane"), not the employer, and carry no text. Swig
    listed 554 of 554 in one reply on 2026-11-28. The posting page is a
    script shell the browser reads.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    profile = resp.json()["data"]
    if profile.get("type") != "brand" or not profile.get("career_portal_enabled"):
        raise ValueError(f"no Harri career portal at {url}: {profile}")
    resp = paced_post(
        _HARRI_SEARCH,
        json={
            "size": _HARRI_WINDOW,
            "start": 0,
            "source": "web",
            "brand_level_ids": [profile["id"]],
            "sort": ["publish_date"],
            "sort_type": "desc",
            "flow": "CAREER_PORTAL",
        },
    )
    resp.raise_for_status()
    data = resp.json()["data"]
    rows = data["results"]
    out: list[JobPosting] = []
    ids: set[int] = set()
    for j in rows:
        ids.add(j["id"])
        places = [
            location_label(
                {"city": loc.get("city"), "region": loc.get("state"), "country": loc.get("country")}
            )
            for loc in j.get("locations") or []
        ]
        p = posting_from_listing(
            company,
            j.get("aliasPosition") or (j.get("position") or {}).get("name"),
            places,
            _harri_posting_url(j),
            _harri_posted(j.get("publishTime")),
            raw={
                k: j.get(k)
                for k in (
                    "id",
                    "brand",
                    "position",
                    "locations",
                    "createdTime",
                    "publishTime",
                    "compensation",
                    "hecs",
                    "cuisines",
                )
            },
        )
        if p:
            out.append(p)
    if len(ids) < int(data["hits"]):
        raise PartialPull(out)
    return out
