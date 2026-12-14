"""Fetch listings from the Coveo board format.

Coveo is a hosted search index. An employer's careers page carries the
index's public configuration and asks Coveo's search API from the browser,
so a Coveo board is the careers page, read through the search it makes.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import PartialPull, paced_get, paced_post, posting_from_listing
from core.fetching.posting import JobPosting

# The careers pages known to carry a Coveo configuration, by host and path.
# Coveo serves from the employer's own host, on a path the employer chose,
# and the page's body is the only thing that says Coveo; a path alone
# (/job-listing) would claim that page on every employer's site. A page is
# added here once it is seen to carry the four inputs `_coveo_config` reads.
COVEO_PAGES = frozenset({("careers.slb.com", "/job-listing")})
# The hidden inputs the page's own search script reads its configuration from
# (SLB's js-atomic-job-listing-search.js, 2026-12-13): the organization, its
# public search key, the search hub and the index source the jobs live in.
_COVEO_INPUTS = ("organizationId", "accessToken", "searchHub", "searchsource")
# Coveo answers at most 1,000 results a request; SLB's 982 came in one.
_COVEO_ROWS = 1000
_CDATA = re.compile(r"^\s*<!\[CDATA\[(.*)\]\]>\s*$", re.S)


def is_coveo_page(host: str, path: str) -> bool:
    return (host, path.rstrip("/")) in COVEO_PAGES


def read_coveo(url: str, company: str) -> list[JobPosting]:
    """POST https://{organization}.org.coveo.com/rest/search/v2

    The search a Coveo careers page makes, with the organization, public key,
    search hub and source its hidden inputs carry (`_coveo_config`); the
    source narrows the organization's index to the jobs, as the page's own
    `@source==` query does. The first reply states `totalCount`, pages
    advance by the results they return, and a pull holding fewer distinct
    postings than the count is partial.

    A result's title and `clickUri` are Coveo's own; its place, date and
    text are the index's fields, which each organization names. These are
    SLB's: `city` and `country` (a list), `jobposteddate` in milliseconds,
    and `description`, the posting's whole body as HTML wrapped in CDATA,
    which the posting page shows between its title block and its footer.
    """
    organization, key, hub, source = _coveo_config(url)
    endpoint = f"https://{organization}.org.coveo.com/rest/search/v2"
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    first = 0
    while stated is None or first < stated:
        resp = paced_post(
            endpoint,
            params={"organizationId": organization},
            json={
                "q": "",
                "cq": f'@source=="{source}"',
                "searchHub": hub,
                "firstResult": first,
                "numberOfResults": _COVEO_ROWS,
            },
            headers={"Authorization": f"Bearer {key}"},
        )
        resp.raise_for_status()
        data = resp.json()
        if stated is None:
            stated = int(data["totalCount"])
        results = data["results"]
        for result in results:
            posting = _coveo_posting(result, company)
            if posting:
                seen[posting.url] = posting
        if not results:
            break
        first += len(results)
    postings = list(seen.values())
    if len(postings) < (stated or 0):
        raise PartialPull(postings)
    return postings


def _coveo_config(url: str) -> tuple[str, str, str, str]:
    """The organization, public search key, search hub and source the careers
    page carries. A page without all four is not a Coveo careers page, and
    reading it as an empty board would retire every posting it had."""
    resp = paced_get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    values = []
    for name in _COVEO_INPUTS:
        field = soup.find("input", id=name)
        value = str(field.get("value") or "").strip() if field else ""
        if not value:
            raise ValueError(f"{url} carries no Coveo {name}")
        values.append(value)
    organization, key, hub, source = values
    return organization, key, hub, source


def _coveo_posting(result: dict, company: str) -> JobPosting | None:
    raw = result.get("raw") or {}
    title = result.get("title")
    place = ", ".join(p for p in (raw.get("city"), *(raw.get("country") or [])) if p)
    posted = raw.get("jobposteddate")
    return posting_from_listing(
        company,
        title,
        [place],
        result.get("clickUri"),
        int(posted) // 1000 if posted else 0,
        raw=raw,
        description=_coveo_text(title, place, raw.get("description")),
    )


def _coveo_text(title: str | None, place: str, body: str | None) -> str:
    """The posting as its page shows it: title, place and body. No text when
    the result has no body (SLB's early-careers program pages), so the page
    tiers read the page."""
    if not body:
        return ""
    cdata = _CDATA.match(body)
    return join_posting_sections(title, place, clean_html(cdata.group(1) if cdata else body))
