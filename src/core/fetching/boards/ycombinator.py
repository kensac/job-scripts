"""Fetch listings from a Y Combinator company's jobs page."""

from __future__ import annotations

import html
import json
import re
from urllib.parse import urljoin, urlparse

from core.fetching.boards.common import Board, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

YC_HOST = "www.ycombinator.com"
# A company's jobs page. The company's slug is the one Work at a Startup
# spells its company page with (bot-md, dataland, rippling: 2026-11-28).
YC_BOARD = re.compile(r"/companies/([a-z0-9][a-z0-9-]*)/jobs")
# Every page of a company on either site: its profile, its jobs page, a
# posting under it.
_YC_COMPANY = re.compile(r"/companies/([a-z0-9][a-z0-9-]*)(?:/|$)")
_WAAS_HOST = "www.workatastartup.com"
# A Work at a Startup company page named by a number (companies/22247)
# redirects to its slug, which only the fetched page names.
_WAAS_NUMBER = re.compile(r"\d+")
# A posting open in several places names them in one string, joined so:
# "New York, NY, US / San Francisco, CA, US" (Rippling, 2026-11-28).
_YC_PLACES = " / "
# The page hands its script the company and its postings as one JSON
# document in the root element's `data-page` attribute.
_YC_PAGE = re.compile(r'data-page="([^"]*)"')


def ycombinator_board_of(url: str) -> tuple[Board, ...]:
    """The jobs page of the company a YC or Work at a Startup company page,
    or a posting under it, belongs to."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host not in (YC_HOST, YC_HOST.removeprefix("www."), _WAAS_HOST, "workatastartup.com"):
        return ()
    company = _YC_COMPANY.match(parsed.path.lower())
    if not company or _WAAS_NUMBER.fullmatch(company.group(1)):
        return ()
    slug = company.group(1)
    return (Board(f"https://{YC_HOST}/companies/{slug}/jobs", slug),)


def yc_page(text: str) -> dict:
    """The props a YC page hands its script, or {} for a page without them."""
    found = _YC_PAGE.search(text)
    if not found:
        return {}
    return json.loads(html.unescape(found.group(1))).get("props") or {}


def ycombinator_employer_site(url: str, text: str) -> str | None:
    """The company's own website, as its YC jobs page names it."""
    company = yc_page(text).get("company") or {}
    site = (company.get("website") or "").strip()
    return site if urlparse(site).scheme in ("http", "https") else None


def read_ycombinator(url: str, company: str) -> list[JobPosting]:
    """GET https://www.ycombinator.com/companies/{slug}/jobs

    The page is server rendered with every open posting the company
    publishes on Work at a Startup in its `data-page` props: Rippling listed
    15 there and 15 on its Work at a Startup page on 2026-11-28. One reply,
    no paging and no count. Each row names the company. Its age is only
    relative and rounded ("about 1 year", "almost 2 years"), so the posting
    has no date and the age stays in the raw record. A slug no company has
    answers 404, and a company hiring nobody answers 200 with no postings. The posting page carries the whole
    text as JobPosting JSON-LD, so the static tier reads it.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    props = yc_page(resp.text)
    if "jobPostings" not in props:
        raise ValueError(f"not a YC jobs page: {resp.text[:200]!r}")
    named = (props.get("company") or {}).get("name") or company
    out: list[JobPosting] = []
    for j in props["jobPostings"] or []:
        path = j.get("url")
        p = posting_from_listing(
            j.get("companyName") or named,
            j.get("title"),
            [x.strip() for x in (j.get("location") or "").split(_YC_PLACES)],
            urljoin(f"https://{YC_HOST}/", path) if path else None,
            0,
            raw={
                k: j.get(k)
                for k in (
                    "id",
                    "type",
                    "role",
                    "roleSpecificType",
                    "salaryRange",
                    "equityRange",
                    "minExperience",
                    "visa",
                    "skills",
                    "createdAt",
                )
            },
        )
        if p:
            out.append(p)
    return out
