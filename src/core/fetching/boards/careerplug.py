"""Fetch listings from the CareerPlug board format."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    posting_from_listing,
    query_value,
    tenant_label,
)
from core.fetching.posting import JobPosting

# CareerPlug serves one platform under two domains: its own and APS's
# white-labelled careers portal, whose pages load CareerPlug's assets and
# carry the same job list markup (Ellie Mental Health on careerplug.com,
# LegalEase on apscareerportal.com, 2026-11-28).
CAREERPLUG_DOMAINS = ("careerplug.com", "apscareerportal.com")
# A tenant's job list, server rendered on its own subdomain.
CAREERPLUG_LIST = "/jobs"
# The platform's own labels beside the common ones. `ats` serves a tenant's
# list under `?subdomain=<tenant>` (ats.apscareerportal.com, linked from
# every APS page); `help` is the help centre.
_CAREERPLUG_OWN = PLATFORM_LABELS | {"ats", "help"}
# A posting's link in the list: /jobs/<id>. Its short link /j/<code> and the
# apply form /jobs/<id>/apps/new are on the same tenant host.
_CAREERPLUG_POSTING = re.compile(r"/jobs/(\d+)")
_HTML = {"Accept": "text/html,application/xhtml+xml"}


def careerplug_tenant(host: str) -> tuple[str, str] | None:
    """The tenant label and domain of a CareerPlug tenant host."""
    for domain in CAREERPLUG_DOMAINS:
        tenant = tenant_label(host, domain, _CAREERPLUG_OWN)
        if tenant:
            return tenant, domain
    return None


def careerplug_board_of(url: str) -> tuple[Board, ...]:
    """The job list of the CareerPlug tenant a page is served from: its
    list, a posting, a short link, its account page or its embed
    (`?embed=1`). app.careerplug.com's brand search spans many employers'
    tenants and names none."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    found = careerplug_tenant(host)
    if found is None:
        domain = next((d for d in CAREERPLUG_DOMAINS if host == f"ats.{d}"), None)
        tenant = query_value(parsed.query, "subdomain").lower()
        if domain is None or not re.fullmatch(r"[a-z0-9-]+", tenant):
            return ()
        found = tenant, domain
    tenant, domain = found
    return (Board(f"https://{tenant}.{domain}{CAREERPLUG_LIST}", tenant),)


def _careerplug_posted(text: str) -> int:
    try:
        day = datetime.datetime.strptime(f"{text} +0000", "%m-%d-%y %z")
    except ValueError:
        return 0
    return int(day.timestamp())


def _careerplug_last_page(soup: BeautifulSoup) -> int:
    """The last page the list's pager names; a list of one page has none."""
    pager = soup.select_one(".pagination")
    if pager is None:
        return 1
    numbers = [
        int(t) for el in pager.find_all(["a", "em"]) if (t := el.get_text(strip=True)).isdigit()
    ]
    return max(numbers, default=1)


def _careerplug_rows(
    host: str, company: str, soup: BeautifulSoup
) -> list[tuple[str, JobPosting | None]]:
    """Every posting row of one page, by its id."""
    rows: list[tuple[str, JobPosting | None]] = []
    for anchor in soup.find_all("a", href=_CAREERPLUG_POSTING):
        if not isinstance(anchor, Tag):
            continue
        posting = _CAREERPLUG_POSTING.fullmatch(str(anchor["href"]))
        name = anchor.select_one(".job-title .name")
        if posting is None or name is None:
            continue
        title = name.get_text(" ", strip=True)
        # The row's label is "<title> in <City, ST>", the place spelled the
        # same way on every tenant; the location column is the tenant's own
        # spelling ("NJ-Morristown-07960" on Ellie, "Houston-TX" on
        # LegalEase, 2026-11-28).
        label = str(anchor.get("aria-label") or "")
        place = label.removeprefix(f"{title} in ") if label.startswith(f"{title} in ") else ""
        column = anchor.select_one(".job-location")
        workplace = column.find("i") if column else None
        posted = anchor.select_one(".job-post-date")
        posted_text = (
            posted.get_text(" ", strip=True).removeprefix("Post Date:").strip() if posted else ""
        )
        rows.append(
            (
                posting.group(1),
                posting_from_listing(
                    company,
                    title,
                    [place],
                    f"https://{host}/jobs/{posting.group(1)}",
                    _careerplug_posted(posted_text),
                    raw={
                        "id": posting.group(1),
                        "location": column.get_text(" ", strip=True)
                        .removeprefix("Location:")
                        .strip()
                        if column
                        else None,
                        "workplace": workplace.get_text(" ", strip=True) if workplace else None,
                        "posted": posted_text or None,
                    },
                ),
            )
        )
    return rows


def read_careerplug(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.careerplug.com/jobs?page={n}

    The tenant's job list, server rendered: pages of 30 rows, each with its
    title, place and posting date and no text, and a pager naming the last
    page; it states no count. Ellie Mental Health listed 656 postings over
    22 pages on 2026-11-28. A page past the end answers 200 with no rows,
    and a tenant that does not exist redirects to app.careerplug.com's sign
    in, so a pull that lands off the tenant host fails. The pull is
    complete only when it read every page the first page's pager names,
    every page but the last held as many rows as the first, and no posting
    came twice. The posting page is server rendered with its text.
    """
    host = urlparse(url).netloc.lower()
    out: list[JobPosting] = []
    seen: set[str] = set()
    complete = True
    first_size = 0
    last = 1
    page = 1
    while page <= last:
        resp = paced_get(
            f"https://{host}{CAREERPLUG_LIST}",
            params={"page": str(page)} if page > 1 else None,
            headers=_HTML,
        )
        resp.raise_for_status()
        if urlparse(resp.url).netloc.lower() != host:
            raise ValueError(f"no CareerPlug tenant at {host}: landed on {resp.url}")
        soup = BeautifulSoup(resp.text, "html.parser")
        rows = _careerplug_rows(host, company, soup)
        if page == 1:
            last = _careerplug_last_page(soup)
            first_size = len(rows)
        elif len(rows) > first_size or (page < last and len(rows) < first_size):
            complete = False
        for posting_id, posting in rows:
            if posting_id in seen:
                complete = False
                continue
            seen.add(posting_id)
            if posting:
                out.append(posting)
        page += 1
    if not complete:
        raise PartialPull(out)
    return out
