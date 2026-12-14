"""Fetch listings from Shopify's careers page."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import PartialPull, paced_get, posting_from_listing
from core.fetching.posting import JobPosting

SHOPIFY_HOST = "www.shopify.com"
SHOPIFY_JOBS = "/careers/jobs"
# What the list's status line says above its rows: "119 roles".
_SHOPIFY_STATED = re.compile(r"([\d,]+)\s+roles?")


def read_shopify(url: str, company: str) -> list[JobPosting]:
    """GET https://www.shopify.com/careers/jobs

    One server-rendered page of every open role, unpaged, with the count on
    its status line ("119 roles") and one `job-row` link per role, which
    names its title and its place by id (`aria-labelledby`,
    `aria-describedby`); a role may also show a teaser line, which is
    neither. A pull holding fewer distinct roles than the status
    line states is partial. On 2026-12-13 the page's 119 rows matched the
    careers sitemap (/careers/sitemap.xml) one for one.

    Rows carry no date and no text. The posting page
    (/careers/{slug}_{uuid}) is server rendered whole, its JobPosting
    schema.org data as microdata rather than JSON-LD, which the static tier
    does not need: it reads the page's text (9,616 characters for an account
    executive role, every section of the posting).
    """
    resp = paced_get(url, headers={"Accept": "text/html"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    status = soup.find("p", attrs={"role": "status"})
    stated = _SHOPIFY_STATED.fullmatch(status.get_text(strip=True)) if status else None
    # The count is what proves the page whole; a page without it is not the
    # list, and reading it as an empty one would close every role.
    if stated is None:
        raise ValueError(f"{url} states no count of roles")
    seen: dict[str, JobPosting] = {}
    for row in soup.select('a[data-component-name="job-row"][href]'):
        place = _named(row, "aria-describedby")
        posting = posting_from_listing(
            company,
            _named(row, "aria-labelledby"),
            [place] if place else [],
            urljoin(url, str(row["href"])),
            0,
            raw={
                "id": row.get("data-component-extra-job-posting-id"),
                "discipline": row.get("data-component-extra-discipline"),
            },
        )
        if posting and posting.url not in seen:
            seen[posting.url] = posting
    postings = list(seen.values())
    if len(postings) < int(stated.group(1).replace(",", "")):
        raise PartialPull(postings)
    return postings


def _named(row: Tag, attribute: str) -> str | None:
    """The text of the element inside `row` whose id `attribute` names, its
    runs of spaces one ("Applied ML Engineering -  GenAI,  AI Agent")."""
    ref = row.get(attribute)
    named = row.find(id=ref) if isinstance(ref, str) and ref else None
    return " ".join(named.get_text(" ").split()) if isinstance(named, Tag) else None
