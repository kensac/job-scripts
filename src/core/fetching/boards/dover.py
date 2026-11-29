"""Fetch listings from the Dover board format."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.fetching.boards.common import (
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    url_segments,
)
from core.fetching.posting import JobPosting

# Every Dover careers page is a script shell on app.dover.com (or jobs.dover.com,
# which app.dover.com/jobs/<slug> redirects to); its script asks the API on
# app.dover.com for the client and then its jobs.
DOVER_HOST = "app.dover.com"
_DOVER_HOSTS = (DOVER_HOST, "jobs.dover.com")
# A client is a UUID. The careers page names it either directly
# (/<name>/careers/<client id>) or by its slug (/jobs/<slug>), which the API
# answers at /careers-page-slug/<slug> with the client id.
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_DOVER_SLUG = r"[A-Za-z0-9][A-Za-z0-9_-]*"
DOVER_JOBS = re.compile(rf"/api/v1/careers-page/({_UUID})/jobs")
DOVER_BY_SLUG = re.compile(rf"/api/v1/careers-page-slug/({_DOVER_SLUG})")
# The page asks for 300 jobs at a time; the reader follows `next` until the
# API stops naming one.
_DOVER_PAGE = 300
# First path segments of app.dover.com and jobs.dover.com that are Dover's
# own routes rather than a client's slug.
_DOVER_ROUTES = frozenset(
    {"api", "apply", "jobs", "startup-jobs", "static", "embed", "login", "signup", "admin"}
)


def _client_page(client: str) -> str:
    return f"https://{DOVER_HOST}/api/v1/careers-page/{client.lower()}/jobs"


def _slug_page(slug: str) -> str:
    return f"https://{DOVER_HOST}/api/v1/careers-page-slug/{slug.lower()}"


def dover_board_of(url: str) -> tuple[Board, ...]:
    """The board a Dover careers page, application page or API call names.

    A page that names the client id reduces to the jobs call; a page that
    names only the slug reduces to the slug lookup, which the reader turns
    into the id with one more request. An application page names the client
    by id or by slug in its first segment (/apply/<client>/<job id>)."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host not in _DOVER_HOSTS:
        return ()
    path = parsed.path
    if found := DOVER_JOBS.fullmatch(path.rstrip("/")):
        return (Board(_client_page(found.group(1)), found.group(1).lower()),)
    if found := DOVER_BY_SLUG.fullmatch(path.rstrip("/")):
        return (Board(_slug_page(found.group(1)), found.group(1).lower()),)
    segments = url_segments(path)
    if len(segments) >= 3 and segments[1] == "careers" and re.fullmatch(_UUID, segments[2]):
        return (Board(_client_page(segments[2]), segments[2].lower()),)
    if len(segments) >= 2 and segments[0] in ("jobs", "apply"):
        client = segments[1]
    elif host == "jobs.dover.com" and segments and segments[0] not in _DOVER_ROUTES:
        client = segments[0]
    else:
        return ()
    if re.fullmatch(_UUID, client):
        return (Board(_client_page(client), client.lower()),)
    if re.fullmatch(_DOVER_SLUG, client):
        return (Board(_slug_page(client), client.lower()),)
    return ()


def read_dover(url: str, company: str) -> list[JobPosting]:
    """GET https://app.dover.com/api/v1/careers-page/{client id}/jobs?offset=&limit=

    The call the careers page makes, paged by `offset` and `limit` with a
    stated `count` and a `next` link on every page. Rows carry title and
    places, no text and no date; the posting page is a script shell, so the
    browser reads it. A slug listings URL
    (/api/v1/careers-page-slug/{slug}) is first turned into the client id by
    the same lookup the page makes. An unknown client or slug answers 404,
    which fails the pull, and an empty board answers count 0. Measured
    2026-11-28: Codingal 11 jobs, IOMETE 3, Turing Labs 2, Castle 0.
    """
    path = urlparse(url).path.rstrip("/")
    if by_slug := DOVER_BY_SLUG.fullmatch(path):
        resp = paced_get(_slug_page(by_slug.group(1)))
        resp.raise_for_status()
        client = str(resp.json()["id"])
        slug = by_slug.group(1).lower()
    elif by_id := DOVER_JOBS.fullmatch(path):
        client = by_id.group(1).lower()
        resp = paced_get(f"https://{DOVER_HOST}/api/v1/careers-page/{client}")
        resp.raise_for_status()
        slug = str(resp.json().get("slug") or client)
    else:
        raise ValueError(f"not a Dover jobs call: {url}")
    seen: dict[str, JobPosting] = {}
    ids: set[str] = set()
    stated = 0
    page: str | None = _client_page(client)
    params: dict[str, str] | None = {"offset": "0", "limit": str(_DOVER_PAGE)}
    while page:
        resp = paced_get(page, params=params)
        resp.raise_for_status()
        data = resp.json()
        stated = max(stated, int(data["count"]))
        for j in data["results"]:
            ids.add(str(j.get("id")))
            # A sample or unpublished job is not on the careers page; the
            # count is held to every row read, kept or not.
            if j.get("is_sample") or j.get("is_published") is False:
                continue
            p = posting_from_listing(
                company,
                j.get("title"),
                [loc.get("name") for loc in j.get("locations") or []],
                f"https://{DOVER_HOST}/apply/{slug}/{j['id']}" if j.get("id") else None,
                0,
                raw=j,
            )
            if p:
                seen.setdefault(p.url, p)
        # `next` is the whole next request, its query included.
        page, params = data.get("next"), None
    rows = list(seen.values())
    if len(ids) < stated:
        raise PartialPull(rows)
    return rows
