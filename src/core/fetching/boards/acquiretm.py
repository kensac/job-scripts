"""Fetch listings from the AcquireTM board format."""

from __future__ import annotations

import datetime
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from core.fetching.boards.common import (
    PLATFORM_LABELS,
    Board,
    PartialPull,
    paced_get,
    paced_post,
    posting_from_listing,
    tenant_label,
)
from core.fetching.posting import JobPosting

# A tenant's career center is <tenant>.acquiretm.com, and its home page lists
# the open positions.
ACQUIRETM_DOMAIN = "acquiretm.com"
ACQUIRETM_HOME = "/home.aspx"
# The platform's own hosts: its site and its asset server.
_ACQUIRETM_OWN = PLATFORM_LABELS | {"cdn"}
# The grid's count, as its status message states it: "40 positions found."
_ACQUIRETM_COUNT = re.compile(r"(\d[\d,]*) positions? found\.?")
# A pager link: javascript:__doPostBack('<grid>','Page$<n>').
_ACQUIRETM_PAGE_LINK = re.compile(r"__doPostBack\('([^']+)','Page\$(\d+)'\)")
# The form controls a browser never sends unless the person pressed them.
_UNSENT_INPUTS = frozenset({"submit", "button", "image", "reset", "file"})


def read_acquiretm(url: str, company: str) -> list[JobPosting]:
    """GET https://{tenant}.acquiretm.com/home.aspx, then POST it per page

    The home page is an ASP.NET form: the first page of a GridView of open
    positions, the count ("40 positions found") and a pager whose links post
    the form back. Each later page is that postback, made as a browser makes
    it: every field of the page's own form sent back exactly as the page
    wrote it, with only the two fields ASP.NET's `__doPostBack` fills,
    `__EVENTTARGET` (the grid) and `__EVENTARGUMENT` (`Page$<n>`), set.

    One hidden field, `locationQuery`, holds a SQL query the page wrote. It
    is returned unread and unchanged, like every other field; nothing here
    builds, edits or adds to any field the page did not write.

    Pages are followed while the pager links the next one, and a pull
    holding fewer distinct postings than the count is partial. A home page
    without the grid's count is another template (Amphenol's own tenant and
    Amphenol Sensors', which listed nothing on 2026-12-13, use two others)
    and fails the pull rather than reading as an empty board. Rows carry the title, the place written "<state>, <city>" and the
    posted date; the posting page is server rendered with JobPosting
    JSON-LD, which the static tier reads.
    """
    resp = paced_get(url)
    resp.raise_for_status()
    form, stated = _acquiretm_form(url, resp.text)
    seen: dict[str, JobPosting] = {}
    page = 1
    while True:
        _acquiretm_rows(form, url, company, seen)
        target = _next_page(form, page + 1)
        if target is None:
            break
        page += 1
        resp = paced_post(
            urljoin(url, str(form.get("action") or url)),
            data=_postback(form, target, f"Page${page}"),
            headers={"Referer": url},
        )
        resp.raise_for_status()
        form, _ = _acquiretm_form(url, resp.text)
    postings = list(seen.values())
    if len(postings) < stated:
        raise PartialPull(postings)
    return postings


def _acquiretm_form(url: str, html: str) -> tuple[Tag, int]:
    """The page's form, which holds the positions grid, and the count it
    states. A page without them is not a page of the grid, and reading it
    as an empty board would retire the board."""
    soup = BeautifulSoup(html, "html.parser")
    grid = soup.select_one("form table[id$=_GridView1]")
    form = grid.find_parent("form") if grid else None
    message = soup.select_one("span[id$=_lblProgressMsg]")
    count = _ACQUIRETM_COUNT.fullmatch(message.get_text().strip()) if message else None
    if form is None or count is None:
        raise ValueError(f"{url} answered no AcquireTM positions grid")
    return form, int(count.group(1).replace(",", ""))


def _next_page(form: Tag, page: int) -> str | None:
    """The control the pager's link to `page` posts back to, or None when
    the pager does not link it (the last page). A pager past ten pages
    links the next ten as "...", with the same argument."""
    for link in form.select("table[id$=_GridView1] a[href]"):
        found = _ACQUIRETM_PAGE_LINK.search(str(link["href"]))
        if found and int(found.group(2)) == page:
            return found.group(1)
    return None


def _postback(form: Tag, target: str, argument: str) -> list[tuple[str, str]]:
    """The form as a browser posts it back from `__doPostBack(target,
    argument)`: every field the page wrote, in its order and unchanged,
    except the two that call fills."""
    fields = _form_fields(form)
    names = {name for name, _ in fields}
    if not {"__EVENTTARGET", "__EVENTARGUMENT"} <= names:
        raise ValueError("the AcquireTM form has no postback fields")
    filled = {"__EVENTTARGET": target, "__EVENTARGUMENT": argument}
    return [(name, filled.get(name, value)) for name, value in fields]


def _form_fields(form: Tag) -> list[tuple[str, str]]:
    """The fields a browser submits from a form (HTML's form data set): each
    enabled named control in document order, a box only when ticked, a list
    as its chosen option, and no button."""
    fields: list[tuple[str, str]] = []
    for control in form.find_all(["input", "select", "textarea"]):
        name = control.get("name")
        if not name or control.has_attr("disabled"):
            continue
        name = str(name)
        if control.name == "textarea":
            fields.append((name, control.get_text()))
        elif control.name == "select":
            options = [o for o in control.find_all("option") if not o.has_attr("disabled")]
            chosen = [o for o in options if o.has_attr("selected")]
            if not chosen and options and not control.has_attr("multiple"):
                chosen = options[:1]
            fields += [(name, _option_value(o)) for o in chosen]
        else:
            kind = str(control.get("type") or "text").lower()
            if kind in _UNSENT_INPUTS:
                continue
            if kind in ("checkbox", "radio"):
                if control.has_attr("checked"):
                    fields.append((name, str(control.get("value", "on"))))
                continue
            fields.append((name, str(control.get("value", ""))))
    return fields


def _option_value(option: Tag) -> str:
    value = option.get("value")
    return str(value) if value is not None else " ".join(option.get_text().split())


def _acquiretm_rows(form: Tag, url: str, company: str, seen: dict[str, JobPosting]) -> None:
    for row in form.select("table[id$=_GridView1] tr"):
        link = row.select_one("a[href*='job_details_clean.aspx']")
        if link is None:
            continue
        place = row.select_one("span[id$=_lCol2]")
        posted = row.select_one("span[id$=_lCol3]")
        posting = posting_from_listing(
            company,
            " ".join(link.get_text(" ").split()),
            [_acquiretm_place(place.get_text())] if place else [],
            urljoin(url, str(link["href"])),
            _acquiretm_posted(posted.get_text() if posted else ""),
        )
        if posting:
            seen.setdefault(posting.url, posting)


def _acquiretm_place(text: str) -> str:
    """The grid writes a place state first ("AZ, Mesa"); the posting page
    writes it "Mesa, AZ"."""
    text = " ".join(text.split())
    state, sep, city = text.partition(", ")
    return f"{city}, {state}" if sep and city and state else text.strip(", ")


def _acquiretm_posted(text: str) -> int:
    """The grid's date is month first (12/08/2026)."""
    try:
        day = datetime.datetime.strptime(f"{text.strip()} +0000", "%m/%d/%Y %z")
    except ValueError:
        return 0
    return int(day.timestamp())


def acquiretm_tenant(host: str) -> str | None:
    """The tenant an AcquireTM host names, or None for the platform's own."""
    return tenant_label(host, ACQUIRETM_DOMAIN, _ACQUIRETM_OWN)


def acquiretm_board_of(url: str) -> tuple[Board, ...]:
    """The home page of the AcquireTM tenant a page or posting is on."""
    tenant = acquiretm_tenant(urlparse(url).netloc)
    if not tenant:
        return ()
    return (Board(f"https://{tenant}.{ACQUIRETM_DOMAIN}{ACQUIRETM_HOME}", tenant),)
