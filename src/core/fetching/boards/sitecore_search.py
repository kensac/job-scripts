"""Fetch listings from the Sitecore Search (Discover) board format.

Sitecore Search is a hosted index a careers site asks from the browser
through Sitecore's Discover API, with a short-lived token the site's own
server hands out. The listings URL is the Discover call itself, with the
widget and the token endpoint in its query, so one reader serves any tenant.
"""

from __future__ import annotations

import datetime
import re
from urllib.parse import parse_qs, urlparse, urlunparse

from core.fetching.ats.common import clean_html, join_posting_sections
from core.fetching.boards.common import PartialPull, paced_post, posting_from_listing
from core.fetching.posting import JobPosting

# Discover's hosts, one per region (discover-euc1 is eu-central-1), and its
# search call, which names the tenant's domain id.
SITECORE_HOST = re.compile(r"discover(?:-[a-z0-9]+)?\.sitecorecloud\.io")
SITECORE_SEARCH = re.compile(r"/discover/v2/\d+")
# What the listings URL's query must name: the widget (`rfk_id`) the site's
# search page asks, the site's endpoint that hands out a token, and the
# locale the domain is configured for (Discover refuses any other with 400).
_SITECORE_QUERY = ("widget", "token", "language", "country")
# Discover answers 400 to a limit over 100 (2026-12-13).
_SITECORE_ROWS = 100


def read_sitecore_search(url: str, company: str) -> list[JobPosting]:
    """POST https://discover-{region}.sitecorecloud.io/discover/v2/{domain}

    The listings URL names the widget, the token endpoint and the locale:
    `?widget=asml_job_search&token=https://www.asml.com/api/search-token&language=en&country=us`.
    A pull first asks the site's endpoint for a token, as the site's page
    does, then pages the widget's content search by offset. The first reply
    states `total_item`, pages advance by the items they return, and a pull
    holding fewer distinct postings than the count is partial. A widget that
    answers with errors fails the pull.

    An item's `name`, `url` and `description` are Discover's own content
    attributes; its place and date are attributes each domain names. These
    are ASML's: `job_location` and `job_date_posted`. The description is the
    posting's whole body as HTML and is stored, with the title and place,
    because ASML's posting pages answer 404 (2026-12-13).
    """
    endpoint, widget, token_url, language, country = _sitecore_target(url)
    token = _sitecore_token(token_url)
    seen: dict[str, JobPosting] = {}
    stated: int | None = None
    offset = 0
    while stated is None or offset < stated:
        resp = paced_post(
            endpoint,
            json={
                "context": {"locale": {"language": language, "country": country}},
                "widget": {
                    "items": [
                        {
                            "entity": "content",
                            "rfk_id": widget,
                            "search": {"limit": _SITECORE_ROWS, "offset": offset, "content": {}},
                        }
                    ]
                },
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        answer = _sitecore_widget(resp.json(), widget, url)
        if stated is None:
            stated = int(answer["total_item"])
        items = answer.get("content") or []
        for item in items:
            posting = _sitecore_posting(item, company)
            if posting:
                seen[posting.url] = posting
        if not items:
            break
        offset += len(items)
    postings = list(seen.values())
    if len(postings) < (stated or 0):
        raise PartialPull(postings)
    return postings


def _sitecore_target(url: str) -> tuple[str, str, str, str, str]:
    """The Discover call, and the widget, token endpoint, language and
    country the listings URL's query names."""
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    values = [(query.get(name) or [""])[0].strip() for name in _SITECORE_QUERY]
    missing = [name for name, value in zip(_SITECORE_QUERY, values, strict=True) if not value]
    if missing:
        raise ValueError(f"{url} names no Sitecore Search {', '.join(missing)}")
    widget, token_url, language, country = values
    if urlparse(token_url).scheme != "https":
        raise ValueError(f"{url}: the token endpoint {token_url} is not an https URL")
    endpoint = urlunparse(parsed._replace(query="", fragment=""))
    return endpoint, widget, token_url, language, country


def _sitecore_token(token_url: str) -> str:
    """The token the site's endpoint hands its own page. ASML's page posts
    `{"force": false}` and gets `{"accessToken": <JWT>}`, a day's token
    scoped to its domain."""
    resp = paced_post(token_url, json={"force": False})
    resp.raise_for_status()
    token = resp.json().get("accessToken")
    if not token:
        raise ValueError(f"{token_url} handed out no token")
    return token


def _sitecore_widget(data: dict, widget: str, url: str) -> dict:
    """The widget's answer. Discover reports a problem with one widget inside
    a 200 (`errors`), which is not an empty board."""
    answer = next((w for w in data.get("widgets") or [] if w.get("rfk_id") == widget), None)
    if answer is None:
        raise ValueError(f"{url}: Discover answered no widget {widget}")
    if answer.get("errors"):
        raise ValueError(f"{url}: widget {widget} answered {answer['errors']}")
    return answer


def _sitecore_posting(item: dict, company: str) -> JobPosting | None:
    title = item.get("name")
    place = item.get("job_location") or ""
    return posting_from_listing(
        company,
        title,
        [place],
        item.get("url"),
        _sitecore_posted(item.get("job_date_posted")),
        raw=item,
        description=_sitecore_text(title, place, item.get("description")),
    )


def _sitecore_text(title: str | None, place: str, body: str | None) -> str:
    """The posting as title, place and body; no text for an item with no
    body, so the page tiers are asked instead."""
    if not body:
        return ""
    return join_posting_sections(title, place, clean_html(body))


def _sitecore_posted(value: str | None) -> int:
    """ASML's `job_date_posted` is a day written as a time without a zone
    (`2026-12-14T00:00:00`); it is read as that day in UTC."""
    if not value:
        return 0
    posted = datetime.datetime.fromisoformat(value)
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=datetime.UTC)
    return int(posted.timestamp())
